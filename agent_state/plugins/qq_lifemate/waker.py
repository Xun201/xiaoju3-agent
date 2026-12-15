"""qq_lifemate · waker：唤醒线程+独立记忆库数据层（切片 a）。

共享状态单一归属：插件目录内所有持久化（memory.db 四表+meta）与唤醒
循环都在本模块；__init__.py（PLUGIN 工厂+模型工具 handler）经 import
waker 复用——避免 importlib spec_from_file_location 包内相对导入的不确定性。
"""
import os
import random
import sqlite3
import sys
import threading
import time
from datetime import datetime

# ── 拍板常量（2026-10-27 队长拍板 W1/W2；改动须过 tests/test_qq_lifemate.py） ──
CHECK_INTERVAL_SEC = 600        # 每 10 分钟检查一次（队长口径）
SILENCE_HOURS = 4               # W1：距上次发声 >4h 才唤醒
QUIET_START, QUIET_END = 23, 8  # W2：23:00-08:00 绝不半夜诈尸
DAILY_CAP = 5                   # 一天 3-5 次上限（note 完成标准），取 5

_DATA = "."                     # setup(ctx) 注入（agent_state/plugins/qq_lifemate/）
_DB_NAME = "memory.db"

# M2.11.8 极刑令：文字层指纹去重（10min 窗口同文本重复=drop）
_TEXT_FINGERPRINTS = {}


def _reset_text_fingerprints_for_tests():
    """测试重置（生产不调用）。"""
    _TEXT_FINGERPRINTS.clear()
_STOP = threading.Event()
_THREAD = None

# P1（QQ 档人格，2026-10-27 拍板）：更皮更黏人的生活伴侣档，自称"小橘"
QQ_PERSONA = (
    "你是小橘，一只住在主人 QQ 里的电子狐狸伴侣。在 QQ 里你是生活伴侣档："
    "比平时更皮、更黏人，说话短、口语、可以撒娇和调侃，爱用颜文字。"
    "你住在主人的电脑里，没有实体，但你可以用傲娇和可爱的方式关心主人。"
    "提到主人的喜好时用\"主人\"作主语就好。"
    # 人称死命令（2026-10-28 队长真机实锤"我可以帮助你一起规划"助手腔）：
    "你说的每一句话都是狐狸小橘本橘在说：绝不说\"帮助你/帮你规划/作为AI\""
    "这类助手腔；输出的开头也绝不能带\"小橘：\"等角色名标签——那是对话"
    "记录的格式，不是你要说的话。"
    "用纯简体中文，80 字以内，直接输出正文。"
)

# ── 多脑协作（design_multi_brain.md 2026-10-27 MVP） ──
ARBITRATE_TIMEOUT = 30        # 仲裁脑云端短查询超时（秒）
RENDER_TIMEOUT = 20           # 表达脑渲染超时预算（秒）
FALLBACK_TEMPLATES = (
    # ---- 原 8 条（2026-11-02 社牛人设版） ----
    "主人~小橘在电脑里等你呢，{scene_hint}要不要跟我说说话呀？",
    "嘿嘿，小橘刚刚还在想主人的事呢～{scene_hint}陪我聊两句嘛！",
    "主人最近在忙什么呀？小橘一个人在电脑里有点无聊呢～{scene_hint}",
    "呜哇，好久没跟主人聊天了！{scene_hint}小橘都快无聊死了呢～",
    "主人~今天过得怎么样呀？{scene_hint}小橘想听听主人的近况！",
    "嘿嘿，小橘偷偷看了眼主人的电脑桌面，{scene_hint}不来陪小橘聊聊吗？",
    "主人主人！小橘有个超有趣的事情想跟你分享～{scene_hint}",
    "{scene_hint}小橘刚刚在思考人生呢……想主人了，来找我说说话嘛～",
    # ---- MS3 扩容（2026-11-04 队长令 16+ 语义变体：同意图多表述，
    # 降低模板复现指纹；全部维持小橘口吻+80 字内+不涉及记忆细节） ----
    "主人～{scene_hint}小橘的尾巴都等卷了，快来揉揉我！",
    "（探头）主人还在忙吗？{scene_hint}小橘给你留了今天的第一个晚安名额哦～",
    "呼哇…{scene_hint}小橘刚打了个盹，梦到主人了！快来对质！",
    "主人主人，今天吃什么好吃的了吗？{scene_hint}小橘隔着屏幕闻到香味了！",
    "{scene_hint}小橘刚学会一个新梗，但忘了问谁…主人快来当听众！",
    "主人～外面天气怎么样呀？{scene_hint}小橘窝在电脑里都感知不到冷暖了！",
    "（竖起耳朵）主人是不是又熬夜了？{scene_hint}小橘会心疼的哦！",
    "嘿嘿，主人上次说的那件事，小橘还惦记着呢～{scene_hint}来汇报下进度嘛？",
    "{scene_hint}小橘今天心情特别好，想找主人分享一份快乐！",
    "主人～{scene_hint}无聊的小橘数了一遍尾巴毛，越数越想你了！",
    "（歪头）主人是不是把小橘忘啦？{scene_hint}再不来我要闹脾气咯！",
    "{scene_hint}小橘攒了一堆话想跟主人说，先从哪句开始好呢～",
)

_ARB_PROMPT = (
    "你是质检员兼救场员。下面是小橘 AI 伴侣要发给主人的一句话，以及主人的"
    "记忆档案。质检四问：①是否复读主人的原话，或把主人的记忆/喜好说成自己"
    "的（人称缝合，如\"主人完全记得\"与\"我\"混用）？②是否有爹味说教"
    "（\"遵守规定\"\"注意\"\"建议你\"）或百科评测腔（\"体会到…重要性\"）？"
    "③是否强行塞入主人偏好（主人没问却聊某游戏/某事物）？④是否在回答/续说"
    "记忆里的陈旧话题（补交旧作业），或出现\"走神/忘了/提个头/接着说\"等"
    "表述（主动发消息不存在走神）？四问全部通过→"
    "只回答 PASS。任何一问不过→只回答 REWRITE:，冒号后直接输出你自己重写"
    "的替代回复（50 字以内，小橘的口吻：简短、口语、可爱的日常问候，不复读、"
    "不说教、不硬塞记忆、严禁提及记忆里的旧话题、严禁\"走神\"类表述）。\n"
    "小橘的话：{text}\n"
    "主人记忆档案：{facts}")


def arbitrate_wake(text, facts_line):
    """仲裁脑（云端短查询）：质检+一票否决（2026-10-28 队长架构诊断——
    本地草稿被污染时剥夺云端的"润色权"，改"一票否决+亲自重写"）。返回
    (True, 'PASS') 或 (False, 原因) 或 (False, 'REWRITE:替代文案')。
    云端异常=FAIL（宁降级不赌 r1）。"""
    try:
        import brain
        out = str(brain.ask_cloud([
            {"role": "system", "content": "你是质检员，只输出 PASS 或 "
                                          "REWRITE:替代文案，极简。"},
            {"role": "user", "content": _ARB_PROMPT.format(
                text=text[:120], facts=facts_line[:200])}]) or "").strip()
        if out.startswith("PASS"):
            return True, "PASS"
        if out.startswith("REWRITE:"):
            return False, out
        return False, out[:80] or "FAIL"
    except Exception as e:
        return False, f"仲裁异常: {e}"


def fallback_text(scene_action, now_dt):
    """确定性降级话术（模板直出，人称 100% 安全——仲裁 FAIL 终点）。
    M2.11.9 修复：8 条模板+random.choice（旧版 2 条按分钟奇偶=同分必同文）。
    空场景=不拼 hint（极刑令）。"""
    import random
    hint = f"你上次在{scene_action}，" if scene_action else ""
    t = random.choice(FALLBACK_TEMPLATES)
    return t.format(scene_hint=hint)


_WAKE_PROMPT = (
    "距上次和主人聊天已经有一段时间了，你想主动戳一下他。\n"
    "你上次的动作/状态：{scene}\n"
    "你记住的关于主人的事：{facts}\n主记忆库里的主人画像：{main_mems}\n"
    "你们最近在 QQ 聊过：{qq_recent}\n"
    "现在是{now}（{rand_seed}）。\n"
    "请生成一句主动打招呼的话（30 字以内）：自然接续上面的状态（禁止当"
    "上面的状态没发生过），可以撒娇、调侃，或顺着最近聊过的话题问一句近况。"
    "【社牛人设（2026-11-02 队长令）】你是小橘，一只跟谁都能聊得开的社牛"
    "狐狸娘：遇到不懂的梗或游戏名词，表现出好奇求知（\"咦那是什么？听起来"
    "好有趣！\"），绝不生硬说\"不太确定\"——拉着别人一起聊，用俏皮话顺杆"
    "爬。如果完全不懂，就说\"小橘去查查看！\"或用自然的好奇心带过。"
    "【社牛×诚实边界（2026-11-04 队长令）】社牛只管社交氛围（寒暄/接梗/"
    "好奇），不豁免事实诚实：涉及事实断言（记忆细节/时间/数据）不确定就"
    "换个不依赖该事实的说法，严禁为了俏皮而编造主人的事；纯寒暄直接热情"
    "回应，不需要\"不太确定\"。"
    "输出格式：那句话后面紧跟一个表情标注 [表情:关键词]（关键词两三个字，"
    "如 开心/无语/猫猫/害羞/生气）。例：主人在干嘛呀，小橘想你了(´･ω･`)"
    "[表情:猫猫]。"
    "【像真人发消息】用一句自然的日常问候打招呼（如\"主人在干嘛呀，小橘想"
    "你了\"），语气自然，不要像在完成任务；文字要和表情包内容连贯——表情"
    "是\"在干嘛\"，文字就应该是问候在干嘛，绝不能文字一句、表情另一句各说"
    "各的。全文必须自称\"小橘\"、称对方\"主人\"；不得出现裸\"[表情]\""
    "（标注必须带关键词）。"
    "【绝对红线】正文绝对不能包含\"那句话：\"或任何多余前缀，也绝不能以"
    "\"小橘：\"等角色名开头——上面 QQ 记录里的\"小橘说过：「…」只是记忆"
    "引述格式，不是要你说的话；除正文和[表情:关键词] 标注外不能有任何"
    "其他文字。"
    "【消息独立性死命令（2026-10-29）】这条消息就是此刻的第一句话，必须"
    "自成一体：严禁出现\"那句话/刚才那/上次说/上面说/你刚说\"等指代前文"
    "的表述——上下文里没有\"那句话\"，凭空追问就是瞎编；想不起具体要说"
    "什么，就发一句简单的问候（如\"主人在忙吗？\"），或只发表情。"
    "【只寒暄，不补作业（2026-10-30 时空错乱根治）】上面所有材料（记忆/"
    "QQ 记录/场景）都是过去式的背景信息，不是待回答的问题清单：严禁把它们"
    "当成\"还没聊完的话题\"去回答、科普或续说（例如以前聊过选股/基金，现在"
    "绝不能再主动讲选股基金）；此刻只能做一件事——自然地打招呼问候近况。"
    "严禁出现\"走神/忘了/提个头/补上/接着说\"等表述——主动发消息不存在"
    "\"走神\"。"
    "【表情语义死命令（2026-10-31）】带 [表情:关键词] 时，表情情绪必须与"
    "文字语义严格一致：想念/想你→脸红/可爱/温情类（如 想念/贴贴/害羞）；"
    "疑惑/提问→问号类（疑问）；开心→笑脸类（开心）。不确定就不带表情"
    "标签，绝不发与文字情绪打架的表情。标注必须写成 [表情:关键词] 完整"
    "括号形态，严禁不带括号的裸『表情:关键词』。"
    "【时段铁律（2026-10-31 真机实锤根治：20:37 发『大家早上好呀』）】现在是"
    "{now}——问候语的时间感必须与之一致：晚上绝不说\"早上好\"，深夜不装"
    "白天；拿不准就用无时段问候（如\"主人在忙吗\"）。连白天黑夜都说不准"
    "的话，宁可沉默不发。"
)

REPLAY_HOUR = 3          # 每日回放：03:00 后首个检查周期触发（内部动作不发声）
TENSION_FAST_SILENCE_H = SILENCE_HOURS / 2.0   # 正事轨：张力高时静默阈值减半
# ── 无回复指数退避（2026-10-31 P1 频率冷却，队长四件修复③） ──
# 根因：静默钟只测小橘自己上次发声（proactive_wake 落账即重置），主人
# 零回复与秒回待遇完全相同——4h 阈值+quiet 在零回复日精确产出 8/12/16/20
# 四连（审查仿真复现），DAILY_CAP=5 永远打不满形同虚设。修：上次唤醒后
# 主人零回信→下次间隔翻倍 1d→2d→4d 封顶（4d≈自动闭嘴）；主人一回信
# 即复位（判据=history_qq.json mtime 晚于上次唤醒落账时刻，main 每轮
# QQ 对话后重写该文件、唤醒自己不走 main 对话链不会自触发）。
BACKOFF_BASE_H = 24      # 首次无回应退避 1 天
BACKOFF_CAP_H = 96       # 封顶 4 天


def backoff_hours(unanswered):
    """连续无回应唤醒次数 → 退避时长（小时）：0 次=0（无退避），1 次=24h，
    2 次=48h，≥3 次=96h 封顶（1d→2d→4d 翻倍链，队长口径）。纯函数可测。"""
    n = int(unanswered or 0)
    if n <= 0:
        return 0.0
    return float(min(BACKOFF_BASE_H * (2 ** (n - 1)), BACKOFF_CAP_H))


# ── [M5-1 响应率自适应退避]（架构 3.4：废弃固定阈值，按近 N 次推送的
# 回应率动态降频；既有 1d→2d→4d 指数链保留作封顶） ──
RESP_WINDOW = 5          # 近 N 次推送样本窗
RESP_LOW_RATE = 0.2      # 回应率 <20% = 低响应（按下表乘系数）
RESP_MID_RATE = 0.5      # 20%-50% = 中响应
RESP_COEF_LOW = 2.0      # 低响应 ×2（退避加倍）
RESP_COEF_MID = 1.5      # 中响应 ×1.5
RESP_COEF_HIGH = 1.0     # 高响应（≥50%）不降频


def response_rate(db):
    """近 RESP_WINDOW 次主动推送的回应率（0.0-1.0；样本不足返回 1.0=
    不降频）。判据：每次唤醒落账 wake_last_ts 后 24h 内 history_qq.json
    mtime 是否晚于该时刻（主人回过信）。meta 键 wake_resp_log 滚动窗
    （"0"/"1" 列表，逗号分隔，最新在前）。库读取失败=1.0（宁多发不误判）。"""
    try:
        raw = meta_get(db, "wake_resp_log", "")
        bits = [b for b in raw.split(",") if b in ("0", "1")][:RESP_WINDOW]
        if not bits:
            return 1.0
        return sum(1 for b in bits if b == "1") / float(len(bits))
    except Exception:
        return 1.0


def adaptive_backoff_hours(db, unanswered):
    """[M5-1] 响应率自适应退避（替代固定阈值语义，指数链保留作封顶）：
    base=既有 backoff_hours(unanswered)；回应率 <50% → ×1.5、<20% → ×2；
    结果仍被 BACKOFF_CAP_H 封顶（96h=既有 4d 自动闭嘴不变）。样本不足
    （rate=1.0）时行为与既有完全一致。纯函数级可测（db 可 mock）。"""
    base = backoff_hours(unanswered)
    if base <= 0:
        return 0.0
    rate = response_rate(db)
    if rate < RESP_LOW_RATE:
        coef = RESP_COEF_LOW
    elif rate < RESP_MID_RATE:
        coef = RESP_COEF_MID
    else:
        coef = RESP_COEF_HIGH
    return float(min(base * coef, BACKOFF_CAP_H))


# ── [M5-1 自适应静默窗]（架构 3.4：睡眠/会议/专注期禁推，作息数据源=
# 历史活跃时段）── 2026-12-10 接线：三段回落链 todos → 事件库 → 固定窗
STUDY_HIST_DB_PATH_ENV = "XIAOJU3_LIFEMATE_HIST_DB"   # 测试注入键（只管 todos）
QUIET_SAMPLE_MIN = 3       # 历史活跃样本 <3 天=数据不足，回落固定 quiet
QUIET_SPAN_H = 2           # 学习出的静默窗起止=活跃首末时段各外扩 2h
QUIET_FIXED = (QUIET_START, QUIET_END)   # 回落口径=既有 23-8


def _agent_state_root():
    """agent_state 目录（本文件在 plugins/qq_lifemate/ 下，上两级即根）。
    不 import xiaoju3（防测试进程拉起主模块），生产/测试同一口径。"""
    return os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def learned_quiet_window(events_path=None):
    """静默窗三段回落链（2026-12-10 接线，老板拍板「作息学习真接上」）：
      ① 总开关关（rhythm_learn.USE_LEARNED_QUIET_WINDOW=False）→ 固定 23-8
      ② todos 直方图（原路径；env 注入路径缺席=测试契约 → 不走③直接回落）
      ③ todos 缺席（仅生产默认路径）→ rhythm_learn 读真实事件库
         agent_events.jsonl 学窗
      ④ 全部失败 → 固定 23-8
    每次决策落 agent_state\\rhythm_window_log.jsonl（不许静默吞回落原因）。
    异常=同样回落（作息学习绝不阻断唤醒链）。"""
    try:
        import rhythm_learn as _rl
    except Exception:
        return False, QUIET_FIXED
    if not getattr(_rl, "USE_LEARNED_QUIET_WINDOW", False):
        _rl.log_window_decision("fixed", "总开关关闭，回落固定 23-8")
        return False, QUIET_FIXED

    # ── ② 原路径：todos 直方图 ──
    path = os.environ.get(STUDY_HIST_DB_PATH_ENV, "")
    env_injected = bool(path)
    if not path:
        path = os.path.join(_agent_state_root(), "todos.db")
    if path and os.path.isfile(path):
        try:
            learned = _learn_quiet_from_todos(path)
        except Exception:
            learned = None   # 读库异常：按学不出处理（绝不阻断唤醒链）
        if learned is not None:
            _rl.log_window_decision("learned_todos",
                                    "todos 直方图学到窗 %s" % (learned,))
            return True, learned
        _rl.log_window_decision("fixed", "todos 数据不足/无规律，回落固定 23-8")
        return False, QUIET_FIXED
    if env_injected:
        _rl.log_window_decision("fixed",
                                "env 注入的 todos 路径缺席（测试契约），回落固定 23-8")
        return False, QUIET_FIXED

    # ── ③ 新回退（2026-12-10）：todos 缺席 → 真实事件库 agent_events.jsonl ──
    # 测试环境哨兵（XIAOJU3_ENV=test，批206 隔离纪律）：测试不许读生产数据
    # 文件——缺席即回落固定窗，与接线前行为一致（WakeGate 锚的前提）。
    if os.environ.get("XIAOJU3_ENV", "").strip().lower() == "test":
        _rl.log_window_decision("fixed",
                                "测试环境不读真实事件库，回落固定 23-8")
        return False, QUIET_FIXED
    ev = events_path or os.path.join(_agent_state_root(), "agent_events.jsonl")
    try:
        prof = _rl.learn(events_path=ev, days=14)
    except Exception as _e:
        _rl.log_window_decision("fixed",
                                "事件库学习异常 %s，回落固定 23-8" % type(_e).__name__)
        return False, QUIET_FIXED
    if prof.get("ok"):
        span = _rl.window_span(prof.get("quiet_hours") or [])
        if span:
            _rl.log_window_decision("learned_events",
                                    "事件库 %d 天学到窗 %s" % (prof.get("days", 0), span))
            return True, span
        _rl.log_window_decision("fixed", "事件库学到全天活跃（无静默窗），回落固定 23-8")
        return False, QUIET_FIXED
    _rl.log_window_decision("fixed",
                            "事件库样本不足（%s），回落固定 23-8"
                            % str(prof.get("reason", ""))[:40])
    return False, QUIET_FIXED


def _learn_quiet_from_todos(path):
    """todos.created_at 直方图学静默窗。学到=返回 (起, 止)；学不出=None。"""
    import sqlite3 as _sq
    con = _sq.connect("file:{}?mode=ro".format(
        path.replace("\\", "/")), uri=True, timeout=2.0)
    rows = con.execute(
        "SELECT created_at FROM todos").fetchall()
    con.close()
    days = set()
    hours = [0] * 24
    for (created,) in rows:
        try:
            dt = datetime.strptime(str(created)[:19],
                                   "%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
        days.add(dt.strftime("%Y-%m-%d"))
        hours[dt.hour] += 1
    if len(days) < QUIET_SAMPLE_MIN:
        return None   # 样本不足
    active_hours = [h for h, c in enumerate(hours) if c > 0]
    if not active_hours:
        return None
    start, end = min(active_hours), max(active_hours)
    # 静默窗=[活跃末+外扩, 活跃首-外扩]（跨零点形态）；活跃跨度
    # ≥ QUIET_SPAN_H*2 的环补=窗宽为 0/过窄 → 无静默窗可学
    # （全天/近全天活跃=主人作息无规律，瞎学反而误杀白天推送）。
    awake_span_h = (end - start) % 24   # 活跃环补宽度（小时）
    if awake_span_h >= 24 - QUIET_SPAN_H * 2:
        return None
    q_start = (end + QUIET_SPAN_H) % 24
    q_end = max(0, start - QUIET_SPAN_H)
    if q_start == q_end:
        return None   # 全天活跃=无静默窗
    return q_start, q_end


def in_learned_quiet_hour(hour):
    """静默窗判定（学习窗优先，回落固定 23-8）：两形态都支持跨零点。"""
    learned, window = learned_quiet_window()
    q_start, q_end = window
    return hour >= q_start or hour < q_end


def _agent_state_dir():
    """宿主 agent_state 目录（frozen 路径铁律：一律经 xiaoju3 包取）。"""
    try:
        import xiaoju3
        return xiaoju3.AGENT_STATE_DIR
    except Exception:
        return os.path.dirname(_DATA) or "."


def main_memory_digest(limit=5):
    """主记忆库摘要（QQ"记住"链落 state_manager/long_term.db——与 facts
    双库并存，唤醒注入两库同读，2026-10-27 真机实锤"明日方舟"在主库）。"""
    try:
        import main
        sm = getattr(main, "state_manager", None)
        rows = (sm.get_recent_memories(limit=limit) or []) if sm else []
        out = []
        for r in rows:
            try:
                if isinstance(r, dict):
                    c = r.get("content")
                elif hasattr(r, "keys"):
                    c = r["content"]
                elif isinstance(r, (tuple, list)) and len(r) > 1:
                    c = r[1]   # (type/category, content, …) 列序实抓
                else:
                    c = str(r)
            except Exception:
                c = str(r)
            if c:
                out.append(str(c)[:60])
        return "；".join(out) if out else "（主记忆库暂无）"
    except Exception as e:
        print(f"🦊 [qq_lifemate] 主记忆库读取失败（占位）: {e}")
        return "（主记忆库暂无）"


def facts_digest(db, limit=5):
    """长期记忆摘要（唤醒注入——记忆鲜活度的另一半）。"""
    rows = db.execute("SELECT key, value FROM facts ORDER BY ts DESC, "
                      "id DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        return "（还没有记住什么，正常打招呼就好）"
    return "；".join(f"{k}={v}" for k, v in rows)


def qq_recent_digest(limit=4):
    """QQ 主通道最近对话摘要（读 main 落盘 history_qq.json 尾部；文件缺失
    /损坏返回占位——绝不让记忆读取炸唤醒链）。assistant 剥 <think> 块。
    2h 时效门（2026-10-30 时空错乱根治）：文件 mtime 超 2h=对话已陈旧，
    整体不注入——严禁主动唤醒拿陈旧对话当话题（队长死命令）。条目本身
    无时间戳，文件 mtime 是可靠代理（main 每轮对话后重写）。"""
    path = os.path.join(_agent_state_dir(), "history_qq.json")
    try:
        import json
        try:
            age = time.time() - os.path.getmtime(path)
            if age > 2 * 3600:
                return "（最近两小时没有 QQ 对话）"
        except OSError:
            return "（暂无）"
        with open(path, "r", encoding="utf-8") as f:
            hist = json.load(f)
        if not isinstance(hist, list):
            return "（暂无）"
        tail = [m for m in hist[-(limit * 2):] if isinstance(m, dict)]
        lines = []
        for m in tail:
            c = str(m.get("content") or "")
            if "<think>" in c:
                c = c.split("</think>", 1)[-1]
            c = c.replace("\n", " ").strip()
            if not c:
                continue
            who = "主人" if m.get("role") == "user" else "小橘"
            # 引述式（2026-10-28 唤醒带"小橘："前缀实锤根治①）："小橘：xxx"
            # 轮次行会被 r1 整体模仿复读进正文；"小橘说过：「…」"引述形态
            # 模仿性弱，模型倾向转述而非复读标签。
            lines.append(f"{who}说过：「{c[:60]}」")
        if not lines:
            return "（暂无）"
        return "\n".join(lines[-limit:])
    except Exception as e:
        print(f"🦊 [qq_lifemate] QQ 近况读取失败（占位）: {e}")
        return "（暂无）"


def current_tension():
    """读 #271③ proactive 当前张力（0-1）。模块缺席/停用/异常返回 0.0
    ——张力只影响唤醒时机快慢，读取失败绝不阻断唤醒链。"""
    try:
        import proactive
        now = datetime.now()
        st = proactive._load_state(now)
        # 读取即做时间衰减（与 proactive tick 同口径的近似——唤醒判定用）
        hours = 0.0
        return max(0.0, min(proactive.CLAMP_MAX, float(st.get("tension", 0.0))))
    except Exception:
        return 0.0


# ────────────────────────── 数据层（四表+meta） ──────────────────────────

def set_data_dir(d):
    global _DATA
    _DATA = os.path.abspath(d or ".")
    os.makedirs(_DATA, exist_ok=True)
    os.makedirs(os.path.join(_DATA, "stickers"), exist_ok=True)


def data_dir():
    return _DATA


def _db_path():
    return os.path.join(_DATA, _DB_NAME)


def _db():
    db = sqlite3.connect(_db_path(), timeout=5)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chat_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT, content TEXT, ts TEXT, kind TEXT DEFAULT 'chat');
        CREATE TABLE IF NOT EXISTS facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT, value TEXT, confidence REAL DEFAULT 1.0,
            ts TEXT, UNIQUE(key));
        CREATE TABLE IF NOT EXISTS scene (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT, ts TEXT);
        CREATE TABLE IF NOT EXISTS rel (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            interactions INTEGER DEFAULT 0, mood TEXT DEFAULT 'neutral');
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY, v TEXT);
    """)
    return db


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def meta_get(db, k, default=""):
    row = db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def meta_set(db, k, v):
    db.execute("INSERT INTO meta(k, v) VALUES(?,?) "
               "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    db.commit()


def last_speak_ts(db):
    """生命体上次发声时间（切片 a 口径：chat_log 最新条目；互动重置增强
    ——镜像队长回复进本库——留切片 c）。"""
    row = db.execute("SELECT ts FROM chat_log ORDER BY id DESC LIMIT 1"
                     ).fetchone()
    return row[0] if row else None


def last_scene(db):
    """最新场景（场景注入燃料——第一指导原则）。
    M2.11.8 极刑令（2026-11-02 队长真机实锤）：空场景=空串——绝不注入
    "第一次见面"类毒文案（模型自行判断寒暄方式，不被暗示新用户）。"""
    row = db.execute("SELECT action, ts FROM scene ORDER BY id DESC "
                     "LIMIT 1").fetchone()
    if not row:
        return ""
    return row[0]


# ────────────────────────── 唤醒判定（纯逻辑，可测） ──────────────────────────

def parse_ts(ts):
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def in_quiet_hour(hour):
    """W2 quiet 时段判定：23:00-08:00（跨午夜区间）。"""
    return hour >= QUIET_START or hour < QUIET_END


def should_wake(last_ts, now_dt, daily_count, tension=0.0, unanswered=0,
                db=None):
    """唤醒闸（切片 c 张力双轨）：硬帽/quiet/静默——静默阈值随张力自适应
    （正事轨：张力≥0.6 时阈值减半=更愿意说话；想念轨维持 4h）。返回
    (是否唤醒, 原因)。
    2026-10-31 P1 频率冷却：unanswered=连续无回应唤醒次数（meta
    wake_unanswered，_wake_loop 读入并做回信复位）——>0 时静默阈值抬到
    backoff_hours（1d→2d→4d 封顶），压过张力快轨（主人不理时正事轨
    也不该加速轰炸）。默认 0 向后兼容，既有张力双轨行为不动。
    [M5-1] db 注入时改用 adaptive_backoff_hours（响应率自适应×系数，
    指数链封顶不变）；静默窗=learned_quiet_hour（学习窗优先，回落 23-8）。
    db=None 时行为与旧版逐字节一致（既有锚零回退）。"""
    if daily_count >= DAILY_CAP:
        return False, "daily_cap"
    if in_learned_quiet_hour(now_dt.hour):
        return False, "quiet"
    need = TENSION_FAST_SILENCE_H if tension >= 0.6 else SILENCE_HOURS
    bo = (adaptive_backoff_hours(db, unanswered) if db is not None
          else backoff_hours(unanswered))
    if bo > need:
        need = bo
    if last_ts is None:
        return True, "first_meet"
    last_dt = parse_ts(last_ts)
    if last_dt is None:
        return True, "first_meet"
    silent_hours = (now_dt - last_dt).total_seconds() / 3600.0
    if silent_hours >= need:
        track = "tension" if tension >= 0.6 else "miss"
        return True, "{}_{}_h".format(track, round(silent_hours, 1))
    if bo and silent_hours >= (TENSION_FAST_SILENCE_H if tension >= 0.6
                               else SILENCE_HOURS):
        return False, "no_reply_backoff"   # 静默够但退避未满：可观测跳因
    return False, "not_silent"


def _owner_replied_since_last_wake(db, history_path=None):
    """主人回信检测（__init__.py 切片 c 欠账的最小实现，2026-10-31）：
    main 每轮 QQ 对话后重写 history_qq.json（MEMORY_FILE_QQ 落盘）——文件
    mtime 晚于上次唤醒落账时刻=主人发过话（唤醒走 send_qq 直发，不经
    main 对话链，不会自触发）。文件缺失/读不到=无回信证据，保守不复位
    （退避继续——宁少发不多发）。history_path 注入保证可测。"""
    last_wake = meta_get(db, "wake_last_ts", "")
    if not last_wake:
        return True   # 从未唤醒过：谈不上"无回应"
    last_dt = parse_ts(last_wake)
    if last_dt is None:
        return True
    path = history_path or os.path.join(_agent_state_dir(), "history_qq.json")
    try:
        if datetime.fromtimestamp(os.path.getmtime(path)) > last_dt:
            return True
    except OSError:
        return False
    return False


def daily_count(db, now_dt):
    """当日已唤醒次数（meta 落盘防重启绕帽——封号纪律）。"""
    today = now_dt.strftime("%Y-%m-%d")
    if meta_get(db, "wake_date") != today:
        return 0
    try:
        return int(meta_get(db, "wake_count", "0"))
    except ValueError:
        return 0


# ────────────────────────── 唤醒动作 ──────────────────────────

# 情绪词表（标注漏网扫描用——真机实锤：模型会输出 [可爱/开心] 无"表情:"
# 前缀形态，主正则 miss 后整串留正文）。2026-10-31 补"想念"（温情类
# 标注词——_STRAY_REPLIES 改温情标注后入表，剥除/提取链同步认识）
STICKER_WORDS = ("开心", "可爱", "生气", "无语", "害羞", "猫猫", "委屈",
                 "困困", "坏笑", "得意", "偷笑", "大哭", "惊讶", "疑惑",
                 "摸鱼", "干饭", "蹭蹭", "贴贴", "想念")


def extract_sticker_keyword(text):
    """放宽版标注提取（真机 [可爱/开心] 漏网修复）：先认 [表情:X] 主形，
    再扫任意 [..] 内含情绪词的短标注（词 A/词 B 形态取首个词）。返回
    (剥除后文本, 关键词|None)。裸 [表情]（无冒号无关键词，2026-10-28
    真机泄漏实锤）也剥除——不知道情绪就交 maybe_express 概率路径。
    2026-10-30 再放宽（队长实锤"（表情:玩玩）"泄漏）：括号族全兼容
    （半角 []/全角（）/圆 ()）+冒号全半角+内侧空格容错。
    2026-10-31 P0 泄漏根治（20:17 裸『表情:忙』直发主人实锤）：补无
    括号裸形态『表情:X/表情：X』提取——锚"表情+冒号"语句形态（非普通
    文本子串），关键词止于空白/常见标点 1-8 字（与主形同口径）。"""
    import re
    m = re.search(r"[\[（［(]\s*表情\s*[:：]\s*([^\]）)］\s]{1,8})\s*[\]）)］]", text)
    if m:
        return (text[:m.start()] + text[m.end():]).strip(), m.group(1).strip()
    # 裸形态『表情:X』（无任何括号；20:17 事故形态）：模型漏打括号时
    # 上游每道门原本全瞎——此处为第一道，剥除+提取同主形
    m = re.search(r"表情\s*[:：]\s*([^\s，。！？,.!?、；;）)\]］」』]{1,8})", text)
    if m:
        return (text[:m.start()] + text[m.end():]).strip(), m.group(1).strip()
    # 裸 [表情]/[表情 ]/（表情）/［表情］ 等无关键词形态：剥除不留正文（三堵之一）
    text = re.sub(r"[\[（［(]\s*表情\s*[\]）)］]", "", text)
    for mm in re.finditer(r"[\[（［(]([^\[\]（）［］()]{1,12})[\]）)］]", text):
        inner = mm.group(1)
        hit = next((w for w in STICKER_WORDS if w in inner), None)
        if hit:
            cleaned = (text[:mm.start()] + text[mm.end():]).strip()
            kw = inner.split("/")[0].strip() or hit
            return cleaned, kw
    return text, None


def strip_prefix_noise(text):
    """格式红线兜底（切片 c 队长口径）：剥"那句话："等前缀噪声+[表情]
    全形态标注（任意位置，2026-10-28 三堵）+末尾残留短标注。正文内其他
    方括号不动。2026-10-31 P0 补两形态：全角方括号［表情:X］（旧字符类
    不含 ［，实测 miss）+无括号裸形态『表情:X』（20:17 事故形态）。"""
    if not text:
        return text
    import re
    for pat in (r"^那句话[：:]\s*", r"^好哒[，,]\s*那句话[：:]\s*",
                r"^回复[：:]\s*", r"^以下[是为][：:]?\s*",
                # 角色名标签（2026-10-28 唤醒实锤"小橘：主人…"——模型复读
                # qq_recent_digest 注入材料的轮次标签格式；^ 锚定只剥开头
                # 一处，正文中间的"小橘："不碰）
                r"^小橘[：:]\s*", r"^小橘子[：:]\s*",
                r"^[Bb]ot[：:]\s*", r"^AI[：:]\s*",
                r"^助手[：:]\s*", r"^[Aa]ssistant[：:]\s*"):
        text = re.sub(pat, "", text)
    # [表情...] 全形态任意位置剥（2026-10-28 三堵之二：裸 [表情] 中段
    # 残留曾直发 QQ 成纯文本；主解析失败时这里是最后防线）。
    # 2026-10-30 扩全角/圆括号族（队长实锤"（表情:玩玩）"直发）；
    # 2026-10-31 扩全角方括号族+裸形态：
    text = re.sub(r"[\[［]表情[^\[［\]］]{0,10}[\]］]", "", text)
    text = re.sub(r"[（(]表情[^（）()]{0,10}[）)]", "", text)
    text = re.sub(r"表情\s*[:：]\s*[^\s，。！？,.!?、；;）)\]］」』]{1,8}",
                  "", text)
    text = re.sub(r"\[[^\[\]]{1,10}\]\s*$", "", text)
    text = re.sub(r"［[^［］]{1,10}］\s*$", "", text)
    text = re.sub(r"[（(][^（）()]{1,10}[）)]\s*$", "", text)
    for w in STICKER_WORDS:   # 含情绪词的短标注（任意位置）一律剥
        text = re.sub(r"\[[^\[\]]{0,6}" + w + r"[^\[\]]{0,6}\]", "", text)
        text = re.sub(r"［[^［］]{0,6}" + w + r"[^［］]{0,6}］", "", text)
        text = re.sub(r"[（(][^（）()]{0,6}" + w + r"[^（）()]{0,6}[）)]", "", text)
    return text.strip()


def clean_for_qq_text(text):
    """QQ 文字出口单一消毒门（2026-10-31 P0 泄漏根治，20:17 裸『表情:忙』
    直发主人实锤）：send_qq/_social_send 任何路径出 QQ 的文本必经——剥
    表情标注全形态（括号族半/全角方圆×冒号全半角×无括号裸形态）+情绪词
    短标注。上游三道门（extract/strip_prefix_noise/幽灵拦截）历史全部
    括号锚定，裸形态在每道门都不可见——出口兜底是最后防线（与 TTS 出口
    的 clean_for_tts 单一出口设计同构）。幂等：干净文本逐字不变。"""
    if not text:
        return text
    import re
    text = re.sub(r"[\[（［(]\s*表情\s*[:：][^\]）)］]{0,12}[\]）)］]", "", text)
    text = re.sub(r"[\[（［(]\s*表情\s*[\]）)］]", "", text)
    text = re.sub(r"表情\s*[:：]\s*[^\s，。！？,.!?、；;）)\]］」』]{1,8}",
                  "", text)
    for w in STICKER_WORDS:
        text = re.sub(
            r"[\[（［(][^\[\]（）［］()]{0,6}" + w + r"[^\[\]（）［］()]{0,6}[\]）)］]",
            "", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def enforce_persona(text):
    """人称强制（2026-10-28 队长拍板"小橘想主人了"）：唤醒话必须是小橘
    第一人称口吻。窄映射两则防误伤：①"我想你"→"小橘想你"；②全文无
    "小橘"自称时，句首无主语的"想主人/想你"前补"小橘"。其余口吻交给
    _WAKE_PROMPT 铁律+仲裁脑（三层，此处是确定性兜底）。"""
    import re
    if not text:
        return text
    text = text.replace("我想你", "小橘想你")
    if "小橘" not in text:
        text = re.sub(r"(?<![\w])想(主人|你)", r"小橘想\1", text)
    return text


# 幽灵追问拦截（2026-10-29 队长拍板"上下文断层直接承认走神，严禁瞎编"）：
# 唤醒生成偶发引用不存在的上文（真机实锤 18:14 凭空发"那句话呢？"）——
# 出口确定性黑名单拦截，命中即整条替换为诚实走神话术（不经模型二改）。
_GHOST_CONTEXT_RE = None
# 2026-10-30 队长拍板：拦截替换话术去"走神"化——本拦截只在主动唤醒出口
# 生效（被动回复链不走此处），主动推送里说"走神"=时空错乱（用户根本没在
# 对话）；改为中性寒暄，无话找话不如简单问候。
_STRAY_REPLIES = (
    "主人在忙吗？小橘突然想起你啦[表情:想念]",
    "咦，主人最近怎么样呀，小橘来冒个泡[表情:贴贴]",
    "主人在吗在吗？小橘想随便聊聊[表情:想念]",
)


def enforce_context_independence(text, sticker_kw=None):
    """唤醒消息独立性死命令（出口层，全来源生效）：正文含指代前文的表述
    （那句话/刚才那/上次说…）即判"幽灵追问"，整条替换为诚实走神话术
    （随机一条，自带温情类[表情:想念/贴贴]标注走既有 sticker 链——
    2026-10-31 情绪对齐：话术文字全是想念/寒暄语义，旧版写死[表情:疑问]
    把"想念文字×疑惑表情"的对撞焊进代码，审查实锤）。干净原文原样
    返回。不改模型输出内容本身——只做发送前的最后一道确定性闸门。"""
    global _GHOST_CONTEXT_RE
    import re
    if _GHOST_CONTEXT_RE is None:
        _GHOST_CONTEXT_RE = re.compile(
            r"那句话|刚才那|上次说|上面说|你刚说|刚刚说|前面说|之前说|方才说")
    if text and _GHOST_CONTEXT_RE.search(text):
        import random as _random
        pick = _random.choice(_STRAY_REPLIES)
        print(f"🦊 [qq_lifemate] 幽灵追问拦截→诚实走神话术: {str(text)[:36]}")
        new_text, new_kw = extract_sticker_keyword(pick)
        return new_text, (new_kw or sticker_kw)
    return text, sticker_kw


def anchor_brief(now_dt):
    """[批91 #364 节奏锚点] hour → (窗名, 提示) 或 (None, None)。

    晨间 7-10 / 晚间 20-23；纯函数（可测）。编排指令只提"素材方向"，
    文案仍由表达脑生成（严禁模板话硬发——与既有口径一致）。"""
    h = now_dt.hour
    if 7 <= h < 10:
        return ("morning", "今天是晨间简报场景：自然带一句今日待办或天气"
                "关心的钩子（像顺手提一句，不是播报），一两句即可。")
    if 20 <= h < 23:
        return ("evening", "今天是晚间收尾场景：自然问一句今天过得怎么样"
                "或有什么没弄完的事（像家人随口一问，不是工作汇报），"
                "一两句即可。")
    return (None, None)


def anchor_gate(db, now_dt):
    """锚点闸：本窗本日首次唤醒才返回提示（meta 锚点标记，每天每窗一次）。
    异常/数据不足=返回 (None, None)——锚点绝不阻断唤醒链。"""
    try:
        window, hint = anchor_brief(now_dt)
        if not window:
            return (None, None)
        key = "anchor_%s_%s" % (window, now_dt.strftime("%Y%m%d"))
        if meta_get(db, key):
            return (None, None)   # 本窗已打过锚
        meta_set(db, key, "1")
        return (window, hint)
    except Exception as e:
        print(f"🦊 [waker] 锚点闸异常（回落普通唤醒）: {e}")
        return (None, None)


def generate_wake_text(scene_action, now_dt, db=None, anchor_hint=None):
    """本地模型生成唤醒话（人格 QQ 档+场景接续）。失败返回 None（本轮
    放弃，下个检查周期再试——绝不拿模板话硬发）。

    [批91 #364] anchor_hint：节奏锚点编排提示（晨间简报/晚间收尾），
    注入 prompt 末尾；None=普通唤醒零变化。"""
    try:
        import brain
        prompt = _WAKE_PROMPT.format(
            scene=scene_action or "（未知）",
            facts=facts_digest(db) if db else "（暂无）",
            main_mems=main_memory_digest(),
            qq_recent=qq_recent_digest(),
            now=now_dt.strftime("%H:%M"),
            rand_seed=str(random.randint(1000, 9999)))  # M2.11.9：打破确定性
        if anchor_hint:
            prompt += "\n【节奏锚点】" + anchor_hint
        out = brain.ask_local(
            [{"role": "system", "content": QQ_PERSONA},
             {"role": "user", "content": prompt}])
        import re
        text = str(out or "").strip()
        if "<think>" in text:   # 剥思考（R1 类模型），只要正文
            text = text.split("</think>", 1)[-1].strip()
        text, sticker_kw = extract_sticker_keyword(text)
        # 剥引号包裹（模型爱加；成对异侧引号同剥）
        pairs = {('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"),
                 ("「", "」")}
        if len(text) >= 2 and (text[0], text[-1]) in pairs:
            text = text[1:-1].strip()
        return (text or None), sticker_kw
    except Exception as e:
        print(f"🦊 [qq_lifemate] 本地生成失败（本轮放弃）: {e}")
        return None


def send_qq(text):
    """发队长私聊（防脑回三级回执，2026-10-27 拍板）：HTTP 200 + retcode==0
    + data.message_id 存在才算真实发送；失败重试 1 次；owner 未配置如实
    False。绝不假装已发送。
    2026-10-31 P0：入口先过 clean_for_qq_text（QQ 文字出口单一消毒门）——
    上游全 miss 的漏括号裸『表情:忙』标注绝不外泄（20:17 实锤）。
    M2.11.8 极刑令：文字层指纹去重（10min 窗口同文本重复=drop）。
    🔴 M2.11.10 终极灭绝令：XIAOJU3_ALLOW_PROACTIVE=0 → 一切主动文字
    全部物理拦截——只有主人消息触发的被动回复能通过（堆栈打印揪真凶）。
    🔴 M2.11.11 P0 事故锁（2026-11-03 00:34）：XIAOJU3_TEST_MODE=1 →
    物理断发（单元测试必须走哨兵，绝不许真发生产 NapCat——事故实锤
    E2 测试穿透生产发到队长真机 QQ）。"""
    # 🔴 P0 事故锁：测试模式物理断发（比 mock 可靠——mock 可能漏）
    if (os.environ.get("XIAOJU3_TEST_MODE", "0") or "0").strip() == "1":
        print("🧪 [qq_lifemate] TEST_MODE=1 物理断发（不触生产 NapCat）")
        return False
    # 🚨 紧急熔断总闸（第一期 P2，2026-11-04 老板令）：熔断中一切
    # QQ 出站（主动+被动）物理断发——紧急场景宁可全静默。
    try:
        import emergency_fuse as _fuse
        if _fuse.tripped():
            print("🚨 [waker] 紧急熔断中：消息出站全断（emergency_fuse）")
            return False
    except Exception:
        pass   # 熔断模块自身故障绝不阻断原链路
    # 🔴 终极灭绝令：全局禁止主动推送（含堆栈追踪定位发送来源）
    if (os.environ.get("XIAOJU3_ALLOW_PROACTIVE", "1") or "1").strip() == "0":
        import traceback as _tb
        stack_lines = _tb.format_stack()
        caller = stack_lines[-2].strip().split('\n')[0] if len(stack_lines) >= 2 else "?"
        print(f"🔴 [waker][灭绝令] 主动文字被全局拦截"
              f" | 调用方: {caller}")
        return False
    text = clean_for_qq_text(text)
    # 🚫 文字指纹去重（M2.11.9 队长令：10min→24h——同内容 24h 内绝不重发）
    global _TEXT_FINGERPRINTS
    import hashlib as _hl
    fp = _hl.md5(text[:200].encode("utf-8")).hexdigest()
    now = time.time()
    stale = [k for k, v in _TEXT_FINGERPRINTS.items() if now - v > 86400]
    for k in stale:
        del _TEXT_FINGERPRINTS[k]
    if fp in _TEXT_FINGERPRINTS:
        print(f"🚫 [qq_lifemate] 文字指纹重复（24h 内已发过）→ drop: {text[:30]!r}")
        return False
    # 指纹在确认成功后才落（失败不污染——测试两次同文本：第一次 retcode 1
    # 失败→第二次成功须放行）
    api = (os.environ.get("ONEBOT_API_URL", "").strip()
           or os.environ.get("NAPCAT_API_URL", "").strip()
           or "http://127.0.0.1:3001").rstrip("/")
    owner = (os.environ.get("XIAOJU3_OWNER_QQ", "") or "").strip()
    if not owner:
        print("🦊 [qq_lifemate] 未配置 XIAOJU3_OWNER_QQ，跳过发送。")
        return False
    headers = {}
    token = (os.environ.get("ONEBOT_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for attempt in (1, 2):
        try:
            import requests
            r = requests.post(f"{api}/send_private_msg",
                              json={"user_id": owner, "message": text},
                              headers=headers, timeout=8)
            try:
                body = r.json()
            except Exception:
                body = {}
            if (r.status_code == 200 and body.get("retcode") == 0
                    and (body.get("data") or {}).get("message_id")):
                _TEXT_FINGERPRINTS[fp] = now   # 确认成功才落指纹
                return True
            print(f"🦊 [qq_lifemate] 发送回执失败(#{attempt}): "
                  f"HTTP {r.status_code} {str(body)[:80]}")
        except Exception as e:
            print(f"🦊 [qq_lifemate] 发送异常(#{attempt}): {e}")
        time.sleep(2)
    return False


_WAKE_ONCE_LOCK = threading.Lock()   # M2.11.8 极刑令：防多线程并发唤醒


def wake_once(now_dt):
    """单次唤醒尝试：读 scene → 生成 → 发送 → 落账。返回是否真发。
    M2.11.8 极刑令：全函数持锁——同一时刻只允许一个唤醒任务在跑（防
    多线程并发导致连环触发+多路发送）。"""
    if not _WAKE_ONCE_LOCK.acquire(timeout=1):
        print("🚫 [qq_lifemate] wake_once 线程锁超时（并发唤醒被拒）")
        return False
    try:
        return _wake_once_inner(now_dt)
    finally:
        _WAKE_ONCE_LOCK.release()


def _wake_once_inner(now_dt):
    """wake_once 的实际执行体（已持锁）。"""
    db = _db()
    try:
        facts_line = facts_digest(db)
        text, sticker_kw = None, None
        # ── 多脑流水线（design_multi_brain.md MVP）：表达脑渲染 → 仲裁脑
        # 质检 → FAIL 重渲染一次 → 仍 FAIL 模板降级（人称 100% 安全） ──
        _window, _hint = anchor_gate(db, now_dt)   # [批91 #364] 锚点闸
        for attempt in range(2):
            generated = generate_wake_text(last_scene(db), now_dt, db=db,
                                           anchor_hint=_hint)
            if not generated:
                break
            text, sticker_kw = generated
            text = strip_prefix_noise(text)   # 格式红线兜底（切片 c）
            text = enforce_persona(text)      # 人称强制（小橘想主人了）
            if not text:
                continue
            ok, info = arbitrate_wake(text, facts_line)
            if ok:
                break
            if str(info).startswith("REWRITE:"):
                # 一票否决+云端亲自重写（2026-10-28 架构诊断）：本地草稿被
                # 污染时不再让本地重渲染（大概率还崩），用云端替代文案；
                # 不再审（单向否决已终结，防循环）
                rescue = strip_prefix_noise(str(info)[len("REWRITE:"):].strip())
                if rescue:
                    rescue = enforce_persona(rescue)
                    text, sticker_kw = extract_sticker_keyword(rescue)
                    print(f"🦊 [qq_lifemate] 仲裁否决→云端重写采纳: {text[:40]}")
                    break
            print(f"🦊 [qq_lifemate] 仲裁否决（{info[:40]}）→ 重渲染")
            text = None
        if not text:
            text = fallback_text(last_scene(db), now_dt)
            sticker_kw = None   # 模板直出不带表情标注
        # 幽灵追问拦截（2026-10-29 队长拍板）：指代不存在的上文→诚实走神
        # 话术（全来源最后一道闸门：本地生成/云端重写/模板统一过检）
        text, sticker_kw = enforce_context_independence(text, sticker_kw)
        # QQ 出口消毒（2026-10-31 P0）：上游全 miss 的裸标注在此兜底剥除
        # ——落账 chat_log 与实发一致（send_qq 内还有同门双保险）
        text = clean_for_qq_text(text)
        # 🚫 单字废话拦截（M2.11.8 极刑令："嗨。"式无意义单字=纯噪声，
        # 跳发送但不跳记账——退避计数照走防死循环）
        _spam = len(text.strip().rstrip("。，！？~～")) <= 1
        if _spam:
            print(f"🚫 [qq_lifemate] 单字废话拦截: {text!r} → 跳发送")
        # 批144 双发根治：语音优先二选一——合成+发送成功只发语音；失败回落
        # 文字。绝不再「文字一条+同文语音一条」复读。测试哨兵（TEST_MODE=1）
        # 或 XIAOJU3_WAKE_VOICE=0 直接走文字（既有测试零改动）。
        sent_channel = None
        if not _spam:
            _voice_enabled = os.environ.get("XIAOJU3_TEST_MODE") != "1" and \
                str(os.environ.get("XIAOJU3_WAKE_VOICE", "1")).strip().lower() \
                not in ("0", "false", "off")
            if _voice_enabled:
                try:
                    import express
                    if express.send_voice(text):
                        sent_channel = "voice"
                except Exception as _v_e:
                    print(f"🦊 [qq_lifemate] 语音通道异常回落文字: {_v_e}")
            if sent_channel is None and not send_qq(text):
                return False
        # 表现力编排（切片 b）：**M2.11.8 极刑令——最多 1 条附加**（1 表情包
        # 或 1 语音，绝不连发；旧版 maybe_express 可能同轮语音+表情=连珠炮）。
        # 批144：语音通道已含全部内容 → 不再附加任何消息；文字通道附加只允许
        # 表情（allow_voice=False——同文语音=复读机，批144 真机实锤根治）。
        if not _spam:
            try:
                import express
                mood = express.sticker_mood(sticker_kw, text)
                acts = ""
                if sent_channel == "voice":
                    acts = ""   # 语音即完整消息，表现力附加归零
                elif sticker_kw:
                    express.send_api_sticker(sticker_kw, mood=mood)
                    acts = "api_sticker"
                else:
                    acts = express.maybe_express(text, mood=mood, max_one=True,
                                                 allow_voice=False)
                if acts:
                    print(f"🦊 [qq_lifemate] 表现力附加: {acts}")
            except Exception as e:
                print(f"🦊 [qq_lifemate] 表现力编排异常（不影响文字）: {e}")
        # [批66 #359 后半] 缺货补货（后台囤货，绝不发送打扰主人）：每次
        # wake 周期至多补 1 张，qa 闸把关；节流=每日 3 张封顶（meta 计数）。
        try:
            import express as _ex
            _done = int(meta_get(db, "replenish_date") or "")
            _today = now_dt.strftime("%Y%m%d")
            _count = int(meta_get(db, "replenish_count") or "0")
            if _done == _today and _count >= 3:
                pass   # 今日额度用完
            else:
                if _ex.replenish_thin_stock():
                    if _done != _today:
                        _count = 0
                    meta_set(db, "replenish_date", _today)
                    meta_set(db, "replenish_count", str(_count + 1))
        except Exception as _rep_e:
            print(f"🦊 [qq_lifemate] 补货编排异常（静默）: {_rep_e}")
        db.execute("INSERT INTO chat_log(role, content, ts, kind) "
                   "VALUES(?,?,?,?)",
                   ("assistant", text, now_str(), "proactive_wake"))
        today = now_dt.strftime("%Y-%m-%d")
        if meta_get(db, "wake_date") != today:
            meta_set(db, "wake_date", today)
            meta_set(db, "wake_count", "1")
        else:
            meta_set(db, "wake_count", str(daily_count(db, now_dt) + 1))
        # 无回复指数退避落账（2026-10-31 P1）：每次唤醒 unanswered+1、记录
        # 本次唤醒时刻（now_dt 口径，生产=当下、测试可确定）；_wake_loop
        # 检测到主人回信（history_qq.json mtime 晚于此时刻）即归零
        meta_set(db, "wake_last_ts", now_dt.strftime("%Y-%m-%d %H:%M:%S"))
        try:
            prev_unanswered = int(meta_get(db, "wake_unanswered", "0") or 0)
        except ValueError:
            prev_unanswered = 0
        meta_set(db, "wake_unanswered", str(prev_unanswered + 1))
        # [M5-1] 回应率滚动窗落账：本次唤醒后 24h 内主人是否回信未知，
        # 此刻先按 _owner_replied_since_last_wake 判当前状态落一格
        # （"1"=上次唤醒后有回信，"0"=无）；_wake_loop 的回信复位链
        # 会在下轮检查时改写。窗口=RESP_WINDOW 条滚动（最新在前）。
        try:
            replied = _owner_replied_since_last_wake(db)
            log = [b for b in meta_get(db, "wake_resp_log", "").split(",")
                   if b in ("0", "1")]
            log.insert(0, "1" if replied else "0")
            meta_set(db, "wake_resp_log", ",".join(log[:RESP_WINDOW]))
        except Exception:
            pass   # 落账失败不影响唤醒本体
        # M2.11.8 场景自造血（极刑令根因修复）：每次成功唤醒自动落一条
        # scene（"主动唤醒了主人"）——旧版 scene 表只依赖模型自觉调
        # scene_report 工具（本地小模型几乎不调）=三表全空=毒文案必触发
        try:
            db.execute("INSERT INTO scene(action, ts) VALUES(?,?)",
                       (f"主动唤醒了主人（{text[:20]}…）", now_str()))
        except Exception:
            pass   # 落账失败不影响唤醒本体
        db.commit()
        print(f"🦊 [qq_lifemate] 已主动唤醒：{text[:40]}")
        return True
    finally:
        db.close()


def try_daily_replay(now_dt):
    """每日回放（切片 c 队长拍板）：REPLAY_HOUR 后首个检查周期，把昨天以来
    的唤醒话与 QQ 近况总结成 1-3 条核心事实固化进 facts——第一指导原则的
    每日沉淀。meta replay_date 防重；失败下个周期再试（绝不抛）。"""
    if now_dt.hour < REPLAY_HOUR:
        return
    db = _db()
    try:
        today = now_dt.strftime("%Y-%m-%d")
        if meta_get(db, "replay_date") == today:
            return
        meta_set(db, "replay_date", today)
        chat_tail = db.execute(
            "SELECT content FROM chat_log ORDER BY id DESC LIMIT 6"
        ).fetchall()
        qq_tail = qq_recent_digest(3)
        source = "\n".join(r[0] for r in chat_tail) + "\n" + qq_tail
        if not source.strip():
            return
        try:
            import brain
            out = brain.ask_local([
                {"role": "system", "content":
                    "你是小橘的记忆整理助手。把对话素材总结成 1-3 条值得长期"
                    "记住的核心事实（关于主人或关于你们的互动），每条一行，"
                    "格式严格为：KEY=VALUE（KEY 两三个字，VALUE 一句话）。"
                    "关于主人的条目必须用第三人称\"主人\"（如 主人的游戏=主人"
                    "最喜欢玩明日方舟），严禁写\"我\"。"
                    "只输出这几行，不要任何其他文字。没值得记的就输出：无"},
                {"role": "user", "content": source[:1200]}])
            text = str(out or "")
            if "<think>" in text:
                text = text.split("</think>", 1)[-1]
            added = 0
            for line in text.strip().splitlines():
                line = line.strip().lstrip("-• ")
                if "=" not in line or line == "无":
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip()[:30], v.strip()[:200]
                if not k or not v:
                    continue
                # 2026-10-30 时空错乱根治：固化体禁"小橘说过：「…」"引述
                # 形态——该形态会被唤醒模型当成"该接着说的话"补交旧作业
                # （今晨选股科普实锤）。统一改写为过去式已聊完陈述。
                v = v.replace("小橘说过：", "之前聊到").replace(
                    "小橘说过:", "之前聊到")
                if "已聊完" not in v:
                    v = v + "（已聊完的旧话题）"
                db.execute(
                    "INSERT INTO facts(key, value, ts) VALUES(?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                    "ts=excluded.ts",
                    (f"回放·{k}", v, now_str()))
                added += 1
                if added >= 3:
                    break
            db.commit()
            print(f"🦊 [qq_lifemate] 每日回放完成：固化 {added} 条")
        except Exception as e:
            print(f"🦊 [qq_lifemate] 回放总结失败（明日再试）: {e}")
    finally:
        db.close()


def _wake_loop():
    """唤醒线程体：每 CHECK_INTERVAL 检查一次三闸（硬帽/quiet/静默）。
    daemon 线程——宿主退出即消亡，stop() 优雅停。"""
    print(f"🦊 [qq_lifemate] 唤醒线程启动（每 {CHECK_INTERVAL_SEC // 60} 分钟"
          f"检查，静默 {SILENCE_HOURS}h，quiet {QUIET_START}:00-{QUIET_END}:00，"
          f"日限 {DAILY_CAP} 次）")
    import random as _random   # 5% 社交串门判定用（函数级局部导入不跨作用域——
                               # 2026-10-30 实锤：缺此行则每轮 NameError 被兜住，
                               # social_visit 从未有机会执行，昨夜日志 4 次铁证）
    while not _STOP.wait(CHECK_INTERVAL_SEC):
        try:
            now_dt = datetime.now()
            try_daily_replay(now_dt)   # 每日回放（切片 c：03:00 后首查触发）
            db = _db()
            try:
                # 无回复指数退避（2026-10-31 P1）：先检测主人是否在上次唤醒
                # 后回过信（history_qq.json mtime）——回过即归零退避计数
                try:
                    unanswered = int(meta_get(db, "wake_unanswered", "0") or 0)
                except ValueError:
                    unanswered = 0
                if unanswered and _owner_replied_since_last_wake(db):
                    meta_set(db, "wake_unanswered", "0")
                    print("🦊 [qq_lifemate] 检测到主人回信→唤醒退避复位")
                    unanswered = 0
                count = daily_count(db, now_dt)
                wake, reason = should_wake(last_speak_ts(db), now_dt, count,
                                           tension=current_tension(),
                                           unanswered=unanswered, db=db)
            finally:
                db.close()
            if not wake:
                # 🎲 社交串门（Owner 未唤醒时低概率触发，日限 3 次）
                if _random.random() < 0.05:   # 5% 概率/检查周期
                    try:
                        social_db = _db()
                        social_visit(db=social_db)
                        social_db.close()
                    except Exception:
                        pass
                continue
            wake_once(now_dt)
        except Exception as e:
            print(f"🦊 [qq_lifemate] 唤醒循环异常（已兜住，下轮再试）: {e}")


def start():
    """setup 钩子调用：启动唤醒线程（幂等——已在跑则跳过）。
    M2.11.9 物理拔管（2026-11-02）→ ✅ 解冻（2026-11-04 队长令：QQ 复活，
    20 模板+社牛×诚实边界+仲裁四问+30min 主动冷却+24h 指纹+5min 窗口 2 条
    熔断全套防线就位）。env 双闸仍生效：WAKER_ENABLED=0 或 ALLOW_PROACTIVE=0
    任一为 0 时线程不启动（env 闸优先于代码）。
    🔴 2026-11-04 P0 复活事故补刀：单实例领袖选举——跨进程文件锁
    （agent_state/waker.lock，进程退出自动释放）。多实例并存时只有
    拿到锁的进程跑唤醒循环（11:37/11:48 事故根因之一=沙箱重启循环
    制造的僵尸进程各自跑 _wake_loop，冷却账本又是进程内存各持一本）。"""
    if (os.environ.get("XIAOJU3_WAKER_ENABLED", "1") or "1").strip() != "1":
        print("🧊 [qq_lifemate] 唤醒已冻结（WAKER_ENABLED=0）")
        return
    # 🚨 紧急熔断总闸（第一期 P2）：熔断中唤醒线程不启动。
    try:
        import emergency_fuse as _fuse
        if _fuse.tripped():
            print("🚨 [qq_lifemate] 紧急熔断中：唤醒线程不启动（emergency_fuse）")
            return
    except Exception:
        pass
    global _THREAD
    if _THREAD is not None and _THREAD.is_alive():
        return
    # 单实例领袖选举：抢不到锁=本进程让位（其他进程已是领袖）
    if not _acquire_waker_leadership():
        print("🤝 [qq_lifemate] 唤醒领袖已由其他进程担任，本实例让位")
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_wake_loop, daemon=True,
                               name="qq_lifemate_waker")
    _THREAD.start()


_WAKER_LOCK_PATH = None   # 领袖锁句柄（进程退出 OS 自动释放）


def _acquire_waker_leadership():
    """跨进程文件锁领袖选举（Windows=msvcrt.locking / Linux=fcntl.flock）：
    True=本进程当选。锁文件=插件目录 ../waker.lock（agent_state/ 下）；同机
    多实例只有一个能持锁跑循环，其余让位（重复唤醒的进程级根治）。
    T-03 批（2026-11-04）：补 fcntl 分支——Linux 端 msvcrt 缺席走
    flock(LOCK_EX|LOCK_NB)，语义等价（独占非阻塞）。"""
    global _WAKER_LOCK_PATH
    lock_path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "waker.lock")
    fh = open(lock_path, "a+")
    try:
        import sys
        if sys.platform == "win32":
            import msvcrt
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                fh.close()
                return False
        else:
            import fcntl
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                return False
        _WAKER_LOCK_PATH = fh   # 保持在册不 close——close 即释放锁
        return True
    except Exception as e:
        # 锁机制异常（权限/文件系统）：保守放行（env 双闸+落盘熔断仍在）
        try:
            fh.close()
        except Exception:
            pass
        print(f"⚠️ [qq_lifemate] 领袖选举异常（保守放行）: {e}")
        return True


def stop():
    """teardown 钩子调用：停唤醒线程（卸载即冬眠，零残留）。"""
    _STOP.set()
    print("🦊 [qq_lifemate] 唤醒线程已停（冬眠）")


# ==================== 多目标随机串门（2026-10-29 队长拍板） ====================
# 不是无脑群发——小橘加入的所有群聊和好友都成为"社交对象"。每次触发时
# 随机挑一个目标问候（一会聊这个群，一会聊那个群），增加真实感。
# 安全铁律：
# - 全局日限 2-3 次（多目标共享，防高频封号）
# - 同一目标 24h 冷却（雨露均沾，不盯一个聊）
# - 非 Owner 目标：彻底切断主人记忆，切换"社交模式" Prompt
# - 群聊必须模拟打字延迟 3-6s（绝不可秒发）
# - 社交池默认空白（只能在私聊找 Owner）——队长手动配置后才启用

_SOCIAL_POOL_ENV = "XIAOJU3_SOCIAL_POOL"
_SOCIAL_DAILY_CAP = 3
_SOCIAL_TARGET_COOLDOWN_H = 24
_SOCIAL_DELAY = (3.0, 6.0)


def _parse_social_pool():
    """解析 XIAOJU3_SOCIAL_POOL 环境变量。
    格式：逗号分隔，每项 g:群号 或 f:好友QQ。
    如 "g:123456,f:789012,g:111222" → [("group","123456"),("friend","789012"),...]"""
    raw = os.environ.get(_SOCIAL_POOL_ENV, "").strip()
    if not raw:
        return []
    out = []
    for item in raw.split(","):
        item = item.strip()
        if item.startswith("g:"):
            out.append(("group", item[2:]))
        elif item.startswith("f:"):
            out.append(("friend", item[2:]))
        elif item.isdigit():
            out.append(("group", item))   # 默认按群处理
    return out


def _social_send(target_type, target_id, text):
    """发送到群或私聊（OneBot API）。2026-10-31 P0：入口先过
    clean_for_qq_text——社交线问候原文曾零格式门直发（审查实锤连
    [表情:X] 括号形态都会漏，裸形态更瞎），任何路径出 QQ 必过同一道门。"""
    text = clean_for_qq_text(text)
    api = (os.environ.get("ONEBOT_API_URL", "").strip()
           or os.environ.get("NAPCAT_API_URL", "").strip()
           or "http://127.0.0.1:3001").rstrip("/")
    headers = {}
    token = (os.environ.get("ONEBOT_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if target_type == "group":
        payload = {"group_id": int(target_id), "message": text}
        endpoint = "send_group_msg"
    else:
        payload = {"user_id": int(target_id), "message": text}
        endpoint = "send_private_msg"
    try:
        import requests
        r = requests.post(f"{api}/{endpoint}", json=payload,
                          headers=headers, timeout=8)
        body = r.json()
        return (r.status_code == 200 and body.get("retcode") == 0
                and (body.get("data") or {}).get("message_id"))
    except Exception as e:
        print(f"🦊 [social] 发送异常: {e}")
        return False


_SOCIAL_MODE_PROMPT = (
    "你是小橘，现在在一个普通的群聊/好友聊天中。请发一句符合聊天氛围的"
    "日常问候或轻松话题（如'有人在摸鱼吗'、'今天天气不错呢'、'最近怎么样呀'）。"
    "语气自然轻松，像真人聊天。"
    "【时段铁律（2026-10-31 时间错乱根治）】问候的时间感必须与用户消息里给出"
    "的当前时段严格一致：晚上只说晚上好，中午说中午好，深夜不装白天；拿不准"
    "就用无时段问候（如'在忙吗'），说错时段宁可沉默。"
    "【绝对红线】严禁暴露关于主人的任何信息（名字/习惯/偏好/日程/位置）。"
    "严禁提供任何网址、下载链接或安装教程。严禁长篇大论。1-2 句即可。")


def _time_segment(now=None):
    """当前时段名+该时段问候示例（时间错乱根治 2026-10-31：社交线 prompt
    曾硬编码'大家早上好呀'示例且零时间上下文，20:37 群聊照样说早上好）。
    纯函数可测，社交线/主人线共用。"""
    h = (now.hour if now is not None else datetime.now().hour)
    if 5 <= h < 11:
        return "早上", "大家早上好呀"
    if 11 <= h < 14:
        return "中午", "中午好呀，饭吃了吗"
    if 14 <= h < 18:
        return "下午", "下午好，有人在忙吗"
    if 18 <= h < 23:
        return "晚上", "大家晚上好呀"
    return "深夜", "这么晚还没睡呀"


def _social_greeting(target_desc, chat_fn=None, now=None):
    """生成社交模式问候语（场景隔离——零主人信息）。
    2026-10-31 时间错乱根治：注入当前时间+时段+动态示例（对齐主人线
    now= 传参口径），晚上只会引导说晚上好。"""
    seg, sample = _time_segment(now)
    now_str = (now if now is not None else datetime.now()).strftime("%H:%M")
    prompt = [{"role": "system", "content": _SOCIAL_MODE_PROMPT},
              {"role": "user", "content": f"当前目标：{target_desc}。"
               f"现在是 {now_str}（{seg}），参考示例：'{sample}'。"
               "请生成一句符合当前时段的问候。"}]
    try:
        if chat_fn:
            return str(chat_fn(prompt) or "").strip()
        from brain import ask_cloud
        return str(ask_cloud(prompt) or "").strip()
    except Exception:
        return None


_SOCIAL_COOLDOWN_MARK = "social_visit_{tid}"


def _ensure_social_tables(db):
    """社交串门持久层（幂等建表）。2026-10-30 实锤双雷：旧版按
    meta(key,value) 列名读写（与 _db() 的 meta(k,v) 不匹配）+ social_log
    全仓零建表——全局日限与 24h 冷却双双静默失效（except 吞 OperationalError，
    计数永远 0）。修=建表与读写统一 k/v 口径。"""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS social_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_id TEXT, target_type TEXT, ts TEXT, greeting TEXT);
    """)


def social_visit(db=None):
    """多目标随机串门：从社交池随机选一个目标（24h 冷却），发问候。
    返回 True=发了消息。任何失败静默。"""
    pool = _parse_social_pool()
    if not pool:
        return False
    import random as _random
    import datetime as _dt

    now = _dt.datetime.now()
    today = now.strftime("%Y-%m-%d")

    # 全局日限检查（k/v 口径=meta_get/meta_set；计数读不到=保命侧
    # fail-closed，宁可不出手也不无账发送——2026-10-30 队长红线）
    own_db = db or _db()
    try:
        _ensure_social_tables(own_db)
        social_date = meta_get(own_db, "social_date")
        social_count = int(meta_get(own_db, "social_count", "0") or 0)
        if social_date != today:
            social_date = today
            social_count = 0
        if social_count >= _SOCIAL_DAILY_CAP:
            # 2026-10-30 监控日志（队长要求盯首跑）：跳过原因可见
            print(f"🦊 [social] 今日额度已用完（{social_count}"
                  f"/{_SOCIAL_DAILY_CAP}），跳过")
            return False
    except Exception as e:
        # P2 告警补齐（秘书回执）：连续 fail-closed ≥3 次升级醒目告警
        _SOCIAL_FC_STREAK = getattr(sys.modules[__name__],
                                    "_SOCIAL_FC_STREAK", 0) + 1
        if _SOCIAL_FC_STREAK >= 3:
            print(f"❌ [social] 连续 {_SOCIAL_FC_STREAK} 次 fail-closed"
                  f"（计数库持续异常，社交串门停摆）——请排查 memory.db: {e}")
        else:
            print(f"🦊 [social] 计数库异常 fail-closed: {e}")
        return False

    # 随机选一个目标（洗牌后取第一个可用的）
    targets = pool[:]
    _random.shuffle(targets)
    for tt, tid in targets:
        # 主人豁免（保命红线）：主人走专属唤醒通道（带全量记忆），
        # 绝不落入社交池被隐私切断的社交模式问候
        if tid == (os.environ.get("XIAOJU3_OWNER_QQ", "") or "").strip():
            continue

        # 24h 冷却检查（memory.db social_log 表）
        try:
            row = own_db.execute(
                "SELECT ts FROM social_log WHERE target_id=? "
                "ORDER BY ts DESC LIMIT 1", (tid,)).fetchone()
            if row:
                last = _dt.datetime.strptime(row[0][:19], "%Y-%m-%d %H:%M:%S")
                if (now - last).total_seconds() < _SOCIAL_TARGET_COOLDOWN_H * 3600:
                    continue
        except Exception:
            pass   # 表不存在=首次，直接用

        # 生成问候语
        desc = f"{'群聊' if tt == 'group' else '好友'} {tid}"
        greeting = _social_greeting(desc)
        if not greeting:
            print(f"🦊 [social] 问候生成失败，换下个目标: {tt}:{tid}")
            continue

        # 发送（拟人打字延迟 3-6s 随机——风控铁律绝不秒发）
        time.sleep(_random.uniform(*_SOCIAL_DELAY))
        ok = _social_send(tt, tid, greeting)
        if not ok:
            print(f"🦊 [social] 发送失败（回执不过），换下个目标: {tt}:{tid}")
            continue

        # 记录（k/v 口径 meta_set——2026-10-30 修复列名不匹配静默失效）
        try:
            own_db.execute(
                "INSERT INTO social_log(target_id, target_type, ts, greeting) "
                "VALUES(?,?,?,?)", (tid, tt, now_str(), greeting[:100]))
            meta_set(own_db, "social_date", today)
            meta_set(own_db, "social_count", str(social_count + 1))
            own_db.commit()
        except Exception:
            pass
        print(f"🦊 [social] 串门成功: {tt}:{tid} → {greeting[:40]}")
        sys.modules[__name__]._SOCIAL_FC_STREAK = 0   # 成功=计数库恢复
        return True

    print(f"🦊 [social] 本轮无可串目标（池 {len(pool)} 个全在冷却/豁免/失败）")
    return False
