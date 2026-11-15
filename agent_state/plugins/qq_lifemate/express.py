"""qq_lifemate · express：表现力编排（切片 b，2026-10-27 队长拍板 M1）。

语音主链 Edge-TTS（音质好才拟人）/ SAPI(pyttsx3 Huihui) 离线兜底；
表情包 stickers/ 情绪标签图库；文字必发，语音/表情低概率附加（拟人
不机械+防刷屏风控——连续语音不超过 1 条/次唤醒）。

发送直接走 OneBot send_private_msg 的 CQ 码消息（notify_master 只收
纯文本；本模块需要 [CQ:record]/[CQ:image]）。
"""
import os
import random
import tempfile
import threading

# 表现力概率（低频拟人；改动须过 tests/test_qq_lifemate_express.py 契约锚）
VOICE_PROB = 0.30
STICKER_PROB = 0.25
EDGE_VOICE = "zh-CN-XiaoyiNeural"    # 晓伊：更活泼元气（2026-10-27 队长拍板换档）

# ==================== 🚨 全局发送熔断闸（M2.11.8 极刑令，2026-11-02） ====================
# 所有出站 CQ 消息（语音/表情包）必过的物理门——3 条铁律：
#   ①冷却锁：上次发送后 60s 内=锁死（防 1 分钟内连环轰炸）
#   ②指纹去重：10 分钟窗口内同内容 Hash 重复=拦截（防"等你呢"×N 重复刷屏）
#   ③窗口硬上限：5 分钟窗口内最多 2 条 CQ 消息（1 文字不计——文字走 send_qq
#     不走 send_cq；CQ 层=语音+表情合计≤2，超量直接 drop 绝不发出）
import hashlib
import time as _time

_SEND_LOCK = threading.Lock()
_LAST_SEND_TS = 0.0
_SEND_FINGERPRINTS = {}   # {hash_hex: ts} — 24h TTL 自动清理（M2.11.9 队长令加严）
_CQ_WINDOW_SEC = 300      # 5 分钟窗口
_CQ_WINDOW_MAX = 2        # 窗口内 CQ 消息硬上限（语音+表情合计）
_FINGERPRINT_TTL = 86400  # 24h（M2.11.9：10min→24h——同内容 24h 内绝不重发）
_PROACTIVE_COOLDOWN = 1800  # 30 分钟（M2.11.9 队长令：主动推送最小间隔）


def _send_circuit_breaker(cq_message, proactive=False):
    """全局发送熔断闸：True=放行 / False=拦截。所有 send_cq 调用前置。
    proactive=True（waker/社交串门等主动推送）时启用 30 分钟冷却；
    被动回复（主人消息触发）只走指纹+窗口计数（无冷却锁——连续对话
    不能被 60s 冷却拦住第二条，E8 场景实测修正）。
    🔴 2026-11-04 P0 复活事故根治：冷却账本从进程内存迁至 memory.db
    落盘（meta 表 k/v）——旧内存账本在多进程/重启循环下各持一本账，
    30min 冷却被"进程分裂"击穿（11:37+11:48 连发实锤）。落盘后全进程
    共享同一本账+跨重启存活，双保险加文件锁防并发撕裂。"""
    global _LAST_SEND_TS
    with _SEND_LOCK:
        now = _time.time()
        last_ts = _breaker_load_ts()
        # ① 冷却锁（仅主动推送 30min；被动回复无冷却）
        if proactive and now - last_ts < _PROACTIVE_COOLDOWN:
            print(f"🚫 [express][熔断] 主动冷却锁"
                  f"（距上次 {round(now - last_ts, 1)}s < {_PROACTIVE_COOLDOWN}s）→ drop")
            return False
        # ② 指纹去重（24h 窗口同内容重复——M2.11.9 队长令从 10min 加严到 24h）
        fp = hashlib.md5(str(cq_message)[:200].encode("utf-8")).hexdigest()
        fps = _breaker_load_fps()
        stale = [k for k, v in fps.items() if now - v > _FINGERPRINT_TTL]
        for k in stale:
            del fps[k]
        if fp in fps:
            print(f"🚫 [express][熔断] 指纹重复（24h 内已发过）→ drop")
            return False
        # ③ 窗口硬上限（5min 内 CQ ≤2 条）
        recent = sum(1 for v in fps.values() if now - v < _CQ_WINDOW_SEC)
        if recent >= _CQ_WINDOW_MAX:
            print(f"🚫 [express][熔断] 窗口硬上限（{_CQ_WINDOW_SEC}s 内已 {recent} 条 ≥ {_CQ_WINDOW_MAX}）→ drop")
            return False
        # 放行：记账（同步落盘——放行而不落=下一进程又是一本空账）
        _LAST_SEND_TS = now
        fps[fp] = now
        _breaker_save(now, fps)
        return True


def _breaker_db_path():
    """熔断账本库路径=qq_lifemate/memory.db（与聊天记忆同库，meta 表）。
    2026-11-04 env 隔离批：支持 XIAOJU3_BREAKER_DB_PATH 覆盖（测试态指
    tmp——此前测试直写生产账本，跑一次套件就把真机指纹/窗口账毒化 24h，
    e8/e10 存量红实锤根因）。对齐 proactive.py DB_ENV 既有模式。"""
    import os as _os
    override = (_os.environ.get("XIAOJU3_BREAKER_DB_PATH") or "").strip()
    if override:
        return override
    # 插件真实部署形态：agent_state/plugins/qq_lifemate/ → agent_state/
    return _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                         "memory.db")


def _breaker_load_ts():
    """读落盘冷却时间戳（读失败=保守 0，即允许发送——账本库异常不瘫痪链路）。"""
    try:
        import sqlite3 as _sq
        c = _sq.connect(f"file:{_breaker_db_path()}?mode=ro", uri=True, timeout=2)
        row = c.execute("SELECT v FROM meta WHERE k='cq_last_ts'").fetchone()
        c.close()
        return float(row[0]) if row else 0.0
    except Exception:
        return 0.0


def _breaker_load_fps():
    """读落盘指纹表 {fp: ts}。"""
    try:
        import sqlite3 as _sq
        c = _sq.connect(f"file:{_breaker_db_path()}?mode=ro", uri=True, timeout=2)
        rows = c.execute("SELECT k, v FROM meta WHERE k LIKE 'cq_fp_%'").fetchall()
        c.close()
        return {k[6:]: float(v) for k, v in rows}
    except Exception:
        return {}


def _breaker_save(last_ts, fps):
    """写回账本（带简易文件锁防并发撕裂；失败只打日志不阻塞发送本体）。"""
    try:
        import sqlite3 as _sq
        import time as _t
        lock = _breaker_db_path() + ".breaker.lock"
        with open(lock, "w") as lf:
            lf.write(str(_t.time()))
        c = _sq.connect(_breaker_db_path(), timeout=3)
        c.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        c.execute("INSERT INTO meta(k, v) VALUES('cq_last_ts', ?) "
                  "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(last_ts),))
        c.execute("DELETE FROM meta WHERE k LIKE 'cq_fp_%'")
        c.executemany("INSERT INTO meta(k, v) VALUES(?, ?)",
                      [(f"cq_fp_{fp}", str(ts)) for fp, ts in fps.items()])
        c.commit()
        c.close()
        import os as _os
        _os.remove(lock)
    except Exception as e:
        print(f"⚠️ [express][熔断] 账本落盘失败（不影响本次发送）: {e}")


def _reset_breaker_for_tests():
    """测试重置（生产不调用）。内存+落盘账本双清——账本已迁落盘
    （2026-11-04 P0 复活事故根治），只清内存则同会话跨测试仍读到
    上一测试写入的窗口/指纹（e8 存量红根因实锤）。"""
    global _LAST_SEND_TS
    with _SEND_LOCK:
        _LAST_SEND_TS = 0.0
        _SEND_FINGERPRINTS.clear()
        _breaker_save(0.0, {})


def _onebot_api():
    api = (os.environ.get("ONEBOT_API_URL", "").strip()
           or os.environ.get("NAPCAT_API_URL", "").strip()
           or "http://127.0.0.1:3001").rstrip("/")
    owner = (os.environ.get("XIAOJU3_OWNER_QQ", "") or "").strip()
    return api, owner


def send_cq(cq_message, proactive=False):
    """发 CQ 码消息给队长（语音/表情共用）。返回是否成功。
    M2.11.9 极刑令：前置全局熔断闸（冷却/指纹/硬上限三防）——任何 CQ
    出站必过此门，超量直接 drop 绝不发出。proactive=True 启用 30min 冷却。
    🔴 M2.11.10 终极灭绝令：XIAOJU3_ALLOW_PROACTIVE=0 → 一切主动推送
    （语音/表情/CQ 码）全部物理拦截——只有主人消息触发的被动回复能通过。
    🔴 M2.11.11 P0 事故锁（2026-11-03 00:34）：XIAOJU3_TEST_MODE=1 →
    物理断发（单元测试必须走哨兵——事故实锤测试穿透生产 NapCat）。"""
    # 🔴 P0 事故锁：测试模式物理断发
    if (os.environ.get("XIAOJU3_TEST_MODE", "0") or "0").strip() == "1":
        print("🧪 [express] TEST_MODE=1 物理断发（不触生产 NapCat）")
        return False
    # 🚨 紧急熔断总闸（第一期 P2，2026-11-04 老板令）：熔断中一切
    # QQ 出站（主动+被动）物理断发——紧急场景宁可全静默。
    try:
        import emergency_fuse as _fuse
        if _fuse.tripped():
            print("🚨 [express] 紧急熔断中：消息出站全断（emergency_fuse）")
            return False
    except Exception:
        pass   # 熔断模块自身故障绝不阻断原链路
    # 🔴 终极灭绝令：全局禁止主动推送
    if (os.environ.get("XIAOJU3_ALLOW_PROACTIVE", "1") or "1").strip() == "0":
        import traceback
        stack = traceback.format_stack()
        caller_file = stack[-2] if len(stack) >= 2 else "unknown"
        print(f"🔴 [express][灭绝令] 主动推送被全局拦截"
              f"（XIAOJU3_ALLOW_PROACTIVE=0）"
              f" | 调用方: {caller_file.strip().split(chr(10))[0]}")
        return False
    if not _send_circuit_breaker(cq_message, proactive=proactive):
        return False   # 熔断拦截（日志已打原因）
    api, owner = _onebot_api()
    if not owner:
        print("🦊 [express] 未配置 XIAOJU3_OWNER_QQ，跳过。")
        return False
    try:
        import requests
        headers = {}
        token = (os.environ.get("ONEBOT_TOKEN", "") or "").strip()
        if token:   # NapCat access_token 校验（2026-10-27 真机 403 实锤）
            headers["Authorization"] = f"Bearer {token}"
        r = requests.post(f"{api}/send_private_msg",
                          json={"user_id": owner, "message": cq_message},
                          headers=headers, timeout=8)
        ok = r.status_code == 200
        if not ok:
            print(f"🦊 [express] CQ 发送失败: HTTP {r.status_code} {r.text[:80]}")
        return ok
    except Exception as e:
        print(f"🦊 [express] CQ 发送异常: {e}")
        return False


# ────────────────────────── 语音（Edge-TTS 主 / SAPI 兜底） ──────────────────────────

# TTS 清洗词表（2026-10-30 实锤"表情玩玩"被念出）：与 waker.STICKER_WORDS
# 同源口径（express 被 waker import，反向 import 会循环——本地同表并注释）；
# 2026-10-31 补"想念"（温情类标注词随词库扩容同步）
_TTS_STRIP_WORDS = ("开心", "可爱", "生气", "无语", "害羞", "猫猫", "委屈",
                    "困困", "坏笑", "得意", "偷笑", "大哭", "惊讶", "疑惑",
                    "摸鱼", "干饭", "蹭蹭", "贴贴", "玩玩", "想念")


def clean_for_tts(text):
    """TTS 前彻底清洗（2026-10-30 队长最高优先级）：剥表情/动作标注全形态
    （方/全角/圆括号 × 半/全角冒号 × 裸表情）+CQ 码残留+情绪词短标注——
    只允许朗读纯净对话正文。单一出口：synthesize_speech 入口必经。
    2026-10-31 P0 泄漏根治补两形态（审查实测 miss）：①全角方括号
    ［表情:X］（旧开类字符不含全角［）；②无括号裸形态『表情:X/
    表情：X』（20:17 事故形态——全链防线原本全瞎，TTS 会把"表情忙"
    当正文念出）。"""
    import re
    text = re.sub(r"\[CQ:[^\]]*\]", "", text or "")
    text = re.sub(r"[\[（［(]\s*表情\s*[:：][^\]）)］]{0,12}[\]）)］]", "", text)
    text = re.sub(r"[\[（［(]\s*表情\s*[\]）)］]", "", text)
    # 裸形态（无括号）：关键词止于空白/常见标点，1-8 字（与主形同口径）
    text = re.sub(r"表情\s*[:：]\s*[^\s，。！？,.!?、；;）)\]］」』]{1,8}",
                  "", text)
    for w in _TTS_STRIP_WORDS:
        text = re.sub(
            r"[\[（［(][^\[\]（）［］()]{0,6}" + w + r"[^\[\]（）［］()]{0,6}[\]）)］]",
            "", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def synthesize_speech(text):
    """文本 → 语音文件路径。Edge-TTS 主链（mp3）；失败 pyttsx3 SAPI 兜底
    （wav，Huihui）；都失败返回 None（本轮放弃语音，文字仍在）。
    入口先 clean_for_tts（2026-10-30 实锤：占位符"（表情:玩玩）"被 TTS
    当正文念出——单一出口清洗保护所有语音调用）。
    🔴 2026-11-04 P0 质量门（1 秒念 14 字事故）：①兜底 WAV 最小 4KB
    （3 字节空壳=pyttsx3 空转产物，念不出人话）；②成品时长≥1.2s——
    低于=合成劣化（语速失真），宁可放弃语音只发文字。"""
    text = clean_for_tts(text)
    if not text:
        return None
    out_dir = tempfile.gettempdir()
    try:
        import edge_tts
        import asyncio
        mp3 = os.path.join(out_dir, f"lifemate_{os.getpid()}_{random.randint(1000, 9999)}.mp3")

        async def _run():
            com = edge_tts.Communicate(text, EDGE_VOICE)
            await com.save(mp3)

        asyncio.run(_run())
        if os.path.isfile(mp3) and _audio_ok(mp3):
            return mp3
    except Exception as e:
        print(f"🦊 [express] Edge-TTS 失败（转 SAPI 兜底）: {e}")
    try:
        import pyttsx3
        engine = pyttsx3.init()
        wav = os.path.join(out_dir, f"lifemate_{os.getpid()}_{random.randint(1000, 9999)}.wav")
        engine.save_to_file(text, wav)
        engine.runAndWait()
        # 🔴 质量门：pyttsx3 空转产出 3 字节壳文件（runAndWait 在某些
        # SAPI 环境静默不合成）——4KB 以下+时长不足全判废，绝不外发
        if os.path.isfile(wav) and os.path.getsize(wav) >= 4096 and _audio_ok(wav):
            return wav
        print("🚫 [express] SAPI 兜底产物未过质量门（空壳/过短）→ 放弃语音")
    except Exception as e:
        print(f"🦊 [express] SAPI 兜底也失败（放弃语音）: {e}")
    return None


def _audio_ok(path):
    """语音成品质量门：存在+≥4KB+时长≥1.2s（按码率估算时长，零依赖——
    WAV=字节率直算；MP3≈大小/24kbps 折算，宁严勿松）。"""
    try:
        size = os.path.getsize(path)
        if size < 4096:
            return False
        if path.lower().endswith(".wav"):
            import wave as _w
            with _w.open(path, "rb") as wf:
                dur = wf.getnframes() / float(wf.getframerate() or 16000)
        else:
            dur = (size * 8) / (24 * 1000)   # 24kbps 估算（保守下限）
        return dur >= 1.2
    except Exception:
        return False


def send_voice(text):
    """合成并发送语音（CQ:record，file:// 绝对路径——NapCat 内部转 silk）。"""
    path = synthesize_speech(text)
    if not path:
        return False
    try:
        ok = send_cq(f"[CQ:record,file=file:///{path}]")
        return ok
    finally:
        try:
            os.remove(path)   # 发完即焚（ NapCat 异步读盘竞态窗口小，失败降文字）
        except OSError:
            pass


# ────────────────────────── 表情包（三轨图库，2026-10-27） ──────────────────────────
# base=只读精选底座 / user=队长上传 / cache=API 抓取经 GLM-4V 视觉质检
# （≥7 分）的沉淀。发送优先级：base+user 随机 → cache → API 搜图（质检门）。

STICKER_TIERS = ("base", "user", "cache")
STICKER_API_ENABLED = True   # API 搜图总开关（False=只走本地三轨）
QA_THRESHOLD = 7             # 视觉质检及格线（1-10 打分制，≥7 才入 cache+发送）
QA_FAIL_RETRY = 1            # 质检不过的重搜次数（重搜仍不过=放弃本次表情）

_QA_PROMPT = (
    "这是一张用于二次元 AI 少女聊天的表情包。请按以下标准打 1-10 分并给出"
    "一句话理由：10=极佳（可爱、清晰、非常契合二次元少女）；7-9=良好（正常"
    "的搞笑/情绪图，画质不错）；4-6=一般（稍微有点老或模糊，勉强能用）；"
    "1-3=极差（古早包浆图、猎奇辣眼睛、带广告、文字杂乱）。"
    "输出格式严格为：分数数字 + 空格 + 一句话理由（例：8 画风可爱清晰）。"
)


def sticker_root():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "stickers")


def pick_sticker(mood=""):
    """三轨挑表情（base/user 优先，cache 次之）：轨内 mood 子目录优先→
    轨根随机。unsorted/ 不进随机池（待人工/视觉分类）。返回绝对路径或
    None（全轨空）。"""
    root = sticker_root()
    mood = (mood or "").strip().lower()
    for tier in STICKER_TIERS:
        tier_dir = os.path.join(root, tier)
        if not os.path.isdir(tier_dir):
            continue
        candidates = []
        mood_dir = os.path.join(tier_dir, mood)
        if mood and os.path.isdir(mood_dir):
            candidates = _list_images(mood_dir)
        if not candidates:
            candidates = _list_images(tier_dir)
        if candidates:
            return random.choice(candidates)
    return None


def _list_images(directory):
    exts = (".jpg", ".jpeg", ".png", ".gif", ".webp")
    out = []
    try:
        for name in os.listdir(directory):
            if name.lower().endswith(exts):
                out.append(os.path.join(directory, name))
    except OSError:
        pass
    return out


def send_sticker(mood=""):
    """本地图库按 mood 发表情。mood 空/None=分不出情绪：宁可不发也不发
    错极性（2026-10-31 队长死命令：发错不如不发）——旧轨根随机兜底正是
    『想你了』配疑惑脸盲盒的来源之一。非空 mood 维持轨内回退（兼容既有
    契约锚：mood 目录缺图回退轨根随机）。"""
    mood = (mood or "").strip().lower()
    if not mood:
        print("🦊 [express] 未识别情绪（宁可不发表情，不发错极性），跳过。")
        return False
    path = pick_sticker(mood)
    if not path:
        print("🦊 [express] 图库空（stickers/ 无图片），跳过表情。")
        return False
    return send_cq(f"[CQ:image,file=file:///{path}]")


# ────────────────────────── 编排（概率附加） ──────────────────────────

def maybe_express(text_sent, mood="neutral", rng=None, max_one=False,
                  allow_voice=True):
    """文字发完后按概率附加语音/表情。返回描述串（日志/测试用）。
    rng 注入保证可测；生产传 None 用全局 random。
    M2.11.8 极刑令（max_one=True）：最多发 1 条附加（语音或表情二选一
    先到先得）——旧版语音+表情可同轮全中=连珠炮轰炸，真机实锤根治。
    批144：allow_voice=False 供文字已发的调用方禁同文语音（复读机根治）。"""
    r = rng or random
    acts = []
    if allow_voice and r.random() < VOICE_PROB:
        if send_voice(text_sent):
            acts.append("voice")
    if max_one and acts:
        return "+".join(acts)   # 已发 1 条（语音）→ 表情不再发
    if r.random() < STICKER_PROB:
        if send_sticker(mood):
            acts.append("sticker")
    return "+".join(acts)


# ────────────────── 表情搜索（切片 b+：主源小尘+备选慕名+自沉淀） ──────────────────

_SEARCH_XCVTS = "https://api.xcvts.cn/api/img/qqbqbss"       # 主源（QQ 官方 gtimg 源）
_SEARCH_MUMING = "https://xiaoapi.cn/v1/meme.php"             # 备选（独立封装站）

# mood → 关键词回退映射（模型标注解析失败时兜底；2026-10-31 情绪对齐
# 补 miss/confused 两类——『想念』『疑问』不再无落脚点）
MOOD_KEYWORDS = {"neutral": "猫猫", "happy": "开心", "angry": "生气",
                 "sad": "委屈", "shy": "害羞", "sleepy": "困",
                 "miss": "想念", "confused": "疑问"}

# ── 情绪极性对齐（2026-10-31 P1：『想你了』落 neutral 疑惑盲盒根治） ──
# 文字情绪 → mood 目录的有序规则表。匹配顺序即声明顺序（匹配顺序修正：
# 负面词先行——"不开心"必须先于"开心"命中，否则误中 happy；想念/温情
# 先于泛化问号）。返回 None=分不出：宁可不发表情也不发错极性（队长
# 死命令：发错不如不发）。
MOOD_RULES = (
    (r"不开心|不高兴|难过|伤心|委屈|想哭|呜", "sad"),
    (r"(?<![不没])开心|哈哈|嘻嘻|嘿嘿|高兴|快乐|笑", "happy"),
    (r"生气|气死|气人|发火|愤怒|笨蛋", "angry"),
    (r"害羞|脸红|不好意思", "shy"),
    (r"困|睡|晚安|瞌睡|打哈欠", "sleepy"),
    (r"想念|想你|思念|好想|亲亲|抱抱|贴贴|蹭蹭|么么|撒娇", "miss"),
    (r"疑问|疑惑|问号|懵|不懂|不明白|啥意思|为什么|怎么|在吗|忙吗|"
     r"在干嘛|干嘛|[?？]", "confused"),
)


def detect_mood(text):
    """文字情绪 → 表情库 mood（None=宁可不发）。纯分类函数，标注词与
    正文共用；wake 侧编排见 sticker_mood（标注词优先）。"""
    import re
    t = str(text or "")
    if not t:
        return None
    for pat, mood in MOOD_RULES:
        if re.search(pat, t):
            return mood
    return None


# 模型标注关键词（STICKER_WORDS 词表）→ mood 目录；未收录词不映射
# （API 关键词搜图链仍可用——关键词搜图天然极性相符；本地宁缺毋滥）。
# 可爱按队长口径归温情类（想念→脸红/可爱）。
STICKER_MOOD = {
    "开心": "happy", "偷笑": "happy", "得意": "happy", "坏笑": "happy",
    "生气": "angry",
    "委屈": "sad", "大哭": "sad",
    "害羞": "shy",
    "困困": "sleepy",
    "想念": "miss", "贴贴": "miss", "蹭蹭": "miss", "可爱": "miss",
    "疑惑": "confused", "疑问": "confused",
    "猫猫": "neutral",
    # 无语/摸鱼/干饭/惊讶等：无把握极性→不映射（发错不如不发）
}


# [批66 #359 后半 2026-11-10] 缺货 mood 自动囤货种子词：图库某 mood 目录
# 低于 THIN_STOCK 阈值时，send_api_sticker 用对应种子词主动搜图并沉淀到
# cache/<mood>/（stash 链既有，URL md5 去重）——neutral 此前仅 1 张、miss
# 7 张，同一情绪永远发同一张（裸露重复）。种子词=中性/想念向常用搜索词，
# 搜图结果经 send_api_sticker 既有 qa 闸后才入池，无把握极性不映射的原则
# 不变（这里只补"已有 mood 的库存深度"，不开新 mood 分类）。
THIN_STOCK = 5
MOOD_SEED_KEYWORDS = {
    "neutral": ["无口", "面无表情", "淡定", "猫猫"],
    "miss": ["想你", "贴贴", "抱抱", "蹭蹭"],
    "sleepy": ["困了", "打瞌睡", "睡觉"],
}


def thin_stock_moods():
    """返回库存低于阈值的 mood 列表（user+cache 两层合计计数）。"""
    root = sticker_root()
    out = []
    for mood in MOOD_SEED_KEYWORDS:
        n = 0
        for tier in STICKER_TIERS:
            d = os.path.join(root, tier, mood)
            if os.path.isdir(d):
                n += len(_list_images(d))
        if n < THIN_STOCK:
            out.append(mood)
    return out


def sticker_mood(keyword=None, text=None):
    """表情链唯一 mood 判定入口（2026-10-31）：模型标注词优先（明示
    情绪），标注词无映射再测正文情绪；均无=返回 None（调用方宁可不发）。
    根治：wake_once 两分支 mood 恒为缺省 'neutral'——『想你了』(温情)
    在代码链里不存在分类入口。"""
    if keyword:
        m = STICKER_MOOD.get(str(keyword).strip())
        if m:
            return m
    return detect_mood(text)


def search_sticker(keyword, page=None):
    """按关键词搜表情图 URL：主源小尘（sticker_url）→ 备选慕名（img_url）。
    page 随机化由调用方传（1/2 页随机避免每次同一张）。失败返回 None。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return None
    pg = page or random.randint(1, 2)
    try:
        import requests
        r = requests.get(_SEARCH_XCVTS, params={"msg": keyword, "page": pg},
                         timeout=10)
        items = (r.json() or {}).get("data") or []
        urls = [x.get("sticker_url") for x in items if x.get("sticker_url")]
        if urls:
            return random.choice(urls)
    except Exception as e:
        print(f"🦊 [express] 主源搜索失败（转备选）: {e}")
    try:
        import requests
        r = requests.get(_SEARCH_MUMING, params={"msg": keyword, "page": pg},
                         timeout=10)
        items = (r.json() or {}).get("data") or []
        urls = [x.get("img_url") for x in items if x.get("img_url")]
        if urls:
            return random.choice(urls)
    except Exception as e:
        print(f"🦊 [express] 备选源也失败: {e}")
    return None


def stash_sticker(url, mood, tier="cache"):
    """异步下载沉淀（三轨制：API 质检通过→cache/<mood>/）。URL md5 去重，
    失败静默。"""
    mood = (mood or "neutral").strip().lower() or "neutral"

    def _dl():
        try:
            import requests
            r = requests.get(url, timeout=15)
            if r.status_code != 200 or not r.content:
                return
            ext = ".gif" if "gif" in r.headers.get("content-type", "") else (
                ".jpg" if "jpeg" in r.headers.get("content-type", "") else ".png")
            d = os.path.join(sticker_root(), tier, mood)
            os.makedirs(d, exist_ok=True)
            import hashlib
            path = os.path.join(d, hashlib.md5(url.encode()).hexdigest()[:12] + ext)
            if os.path.exists(path):
                return   # 已沉淀过（URL md5 去重）
            with open(path, "wb") as f:
                f.write(r.content)
        except Exception as e:
            print(f"🦊 [express] 沉淀失败（静默）: {e}")

    threading.Thread(target=_dl, daemon=True).start()


def qa_score(image_path):
    """GLM-4V 视觉质检（1-10 打分制，队长口径）：返回 (分数, 理由)。
    解析失败默认 5 分（<7=不过）；视觉链异常返回 (0, 原因)。"""
    try:
        from vision_tools import vision_ask_image
        ans = str(vision_ask_image(image_path, _QA_PROMPT) or "")
    except Exception as e:
        return 0, f"视觉链异常: {e}"
    import re
    m = re.search(r"([1-9]|10)", ans)
    score = int(m.group(1)) if m else 5   # 解析失败按 5（<7 拒，宁缺毋滥）
    reason = ans.strip()[:60]
    return score, reason


def _download_temp(url):
    """图片 URL → 临时文件（质检用）。失败返回 None。"""
    try:
        import requests
        r = requests.get(url, timeout=15)
        if r.status_code != 200 or not r.content:
            return None
        fd, path = tempfile.mkstemp(suffix=".img")
        with os.fdopen(fd, "wb") as f:
            f.write(r.content)
        return path
    except Exception:
        return None


def replenish_thin_stock():
    """[批66 #359 后半] 缺货 mood 自动囤货（每 wake 周期至多 1 张/次调用，
    qa 闸把关）：随机挑一个缺货 mood → 种子词搜图 → 质检通过只沉淀不发送
    （补库存是后台动作，绝不打扰主人对话）。返回补货 mood 或 None。"""
    moods = thin_stock_moods()
    if not moods:
        return None
    mood = random.choice(moods)
    keyword = random.choice(MOOD_SEED_KEYWORDS[mood])
    url = search_sticker(keyword)
    if not url:
        return None
    tmp = _download_temp(url)
    if tmp is None:
        return None
    try:
        score, _reason = qa_score(tmp)
        if score >= QA_THRESHOLD:
            stash_sticker(url, mood, tier="cache")
            print(f"🦊 [express] 缺货补货: {mood} ← 「{keyword}」"
                  f"（质检 {score} 分）")
            return mood
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return None


def send_api_sticker(keyword, mood=None):
    """API 搜图 + 视觉质检门（≥7 分才发+入 cache）：搜→下载→打分→
    发送+沉淀；不过关重搜，重搜尽仍不过=放弃本次表情（宁缺毋滥）。
    2026-10-31 情绪对齐：mood=None（情绪分不出）时绝不降级本地图库
    盲盒——宁可不发；质检过的图只沉淀进已知 mood（防污染 neutral 池）。"""
    if not STICKER_API_ENABLED:
        return send_sticker(mood) if mood else False
    for attempt in range(1 + QA_FAIL_RETRY):
        url = search_sticker(keyword)
        if not url:
            break   # 双源挂：走本地降级
        tmp = _download_temp(url)
        if tmp is None:
            continue
        try:
            score, reason = qa_score(tmp)
            print(f"🦊 [express] 质检 {keyword}#{attempt + 1}: {score} 分（{reason}）")
            if score < QA_THRESHOLD:
                continue   # 不过关：重搜
            ok = send_cq(f"[CQ:image,file={url}]")
            if ok and mood:
                stash_sticker(url, mood, tier="cache")
            return ok
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    print("🦊 [express] 质检无合格图，降级本地图库")
    return send_sticker(mood) if mood else False
