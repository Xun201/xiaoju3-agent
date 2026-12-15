"""小橘3号 · 监控仪表盘（Flask，:5003）。

按《功能文档》§9 /《架构设计文档》§2：
- GET /          旧版蓝色单页（内联 HTML，含运行时长与回复来源标签，兼容保留）。
                 已一并处理文档 §3 标注的已知问题：改读新接口嵌套字段
                 {code, data:{cpu, memory, temperature, timestamp}}，让旧版
                 监控真正可用（运行时长由服务端注入的 boot_ts 推算）。
- GET /console   托管新版控制台（index.html + console.js + desktop-pet.js），
                 静态目录为项目根。
- GET /api/status   {code, data:{cpu, memory, temperature, timestamp, tts_voice}}：
                 psutil 取 cpu/memory；温度三平台优先级（用户口径，修复 psutil
                 在 Windows 读不到恒 0 的问题）：① psutil sensors →
                 ② Windows wmi（MSAcpi_ThermalZoneTemperature，开尔文×10 转摄氏）
                 → ③ Linux/香橙派 /sys/class/thermal（÷1000），全部失败返回
                 字符串 "暂无温度"；tts_voice 为前端 TTS 音色（.env TTS_VOICE，
                 与组 B 前端契约）。
- GET /api/balance  {code, data:{balance, currency, today_usage, is_peak}}：
                 GET CLOUD_BALANCE_URL + Bearer CLOUD_KEY；today_usage 按文档
                 口径恒 0.0（真实消耗统计未接入）；无 KEY / 请求失败回退 0.0
                 并附错误提示。
- POST /api/chat    直连 brain.smart_ask（不经 main.py 路由层、不写 QQ/网页
                 双通道记忆），JSON 入参 {message, history?}，返回
                 {code, data:{reply, source}}；成功问答追加落盘控制台会话
                 历史 history_console.json（与 QQ/网页双通道同口径，
                 50 条滚动截断——功能文档 §12 安全增强 / 界面文档 §10.4 近期项）。
                 回复在返回与落盘前统一经 web_sanitize.sanitize_for_web 净化
                 （face 码→Emoji、image 码→[表情]、其余 CQ 码剥除）——共享
                 大脑链路带回的 QQ 专用 CQ 码不再漏进网页；QQ 通道
                 （main.py /onebot → NapCat）不经此处，发图能力不受影响。
- GET /api/history  {code, data:{messages:[...]}}：控制台聊天历史（role/content，
                 assistant 条目附 source 来源标签），供前端页面加载时渲染。
                 扩展契约（2026-10-01 跨组钉死）：?source=terminal 读取
                 agent_state/history_terminal.json（终端 CLI 通道，R3 写入端
                 xiaoju3.CLI_MEMORY_FILE），文件缺失返回空列表；缺省仍为
                 history_console.json（现状不变）。
- DELETE /api/history 清空控制台聊天历史（确认语义由前端 confirm 承担）。
- POST /api/tts     Edge-TTS 语音合成（用户口径：人类少女音、免费无 Key）：
                 JSON {text, voice?} → audio/mpeg 音频流；edge_tts 延迟导入，
                 服务端未安装 → 501 JSON 中文提示（不让 import 崩溃）；
                 默认音色 zh-CN-XiaoxiaoNeural（晓晓·温柔女声）。
- GET /api/tts      Edge-TTS 自然女声音色表（EDGE_VOICES 常量，前端参考）。

【QQ 接入层并入（2026-10-01 架构合并：彻底废弃 5002 端口）】
- POST /onebot     OneBot 11 webhook（LLOneBot 上报，原 :5002 main.py 路由
                 原样迁入）：视图只做 JSON 解析 + meta_event 心跳日志标记，
                 业务处理一字未改地调 main.onebot_event（think 剥离、触发词/@、
                 图片收藏、戳一戳、LLOneBot 容错均在 main 纯逻辑模块内）。
- GET /api/health  迁移守望探测端点（migration.health_bp 一行注册，随 :5002
                 一并迁入本进程）。
- 💓 心跳 / 多设备守望：dashboard 直接运行（__main__）时经
                 main.start_background_services() 拉起（原 main.py 启动点）。
- 访问日志刷屏抑制：werkzeug logger 挂 _PollAccessFilter（/api/status、
  /api/balance、/api/history 轮询）与 _HeartbeatAccessFilter（/onebot
  meta_event 心跳，原 main.py 过滤器迁入），各自拦截，其余照常输出。

三接口按文档 §9.1 口径均无鉴权（X-API-Key 门禁为规划项 🔜）。
"""
import collections
import glob
import functools
import logging
import os
import sys
import re
import sqlite3
import threading
import time
from datetime import datetime

import main  # QQ 接入层业务逻辑模块（架构合并：webhook 业务体宿主于此进程）
import system_handler  # 系统域 handler（批 C.1：creator 本体迁入，署名卡直调）
import todo_handler  # 待办域 handler（批 C.3：todo 本体迁入，控制台两通道直调）
import soul_sync  # 灵魂同步（#319 批 2：回写端点审计/outbox 常量）
import migration  # 灵魂收包共用校验/落盘（#319 批 2：apply_soul_bundle_to_core）
import paths  # 双根路径锚（方案 §1）：资源根=静态托管基准，非 frozen 与项目根同值
import vision_tools  # 仅用 preheat_openai_async（拍板①）；随 main→tools 链已加载，零额外开销
import psutil
import requests
from flask import Flask, Response, g, jsonify, redirect, render_template_string, request, send_from_directory

from agent_state.state_manager import state_manager  # 待办清单存储（2026-10-04）
import brain  # 流式路由用 brain.smart_ask_stream（C2）；同步链仍用下方 smart_ask 具名导入
from brain import load_memory, save_memory, smart_ask  # 直连大脑（架构设计文档 §2：仪表盘 /api/chat 绕过路由层）
from migration import health_bp  # 迁移守望探测端点（架构 §8，原 :5002 注册点迁入）
from plugins import todo_extractor  # 最近提取任务状态（待办卡片"⏳ 正在阅读"）
from web_sanitize import sanitize_for_web  # Web 出口 CQ 码净化（QQ 通道不经此处）
from xiaoju3 import (AGENT_STATE_DIR, CLOUD_BALANCE_URL, CLOUD_KEY,
                     DASHBOARD_PORT, MAX_MESSAGES, TTS_VOICE,
                     XIAOJU3_VERSION)


def _pick_free_port(preferred=None, probes=(5004, 5005, 5006, 5007, 5008)):
    """P1 端口冲突自愈（2026-11-05 老板令）：preferred 被占时顺延探测。

    返回 (port, shifted)：preferred 可用 → (preferred, False)；被外部
    程序占 → probes 首个可用口 → (port, True)。全占 → 回退 preferred
    （app.run 报错走既有失败路径，不静默漂移）。纯 socket bind 试占。
    """
    import socket
    preferred = preferred or DASHBOARD_PORT

    def _free(p):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.bind(("0.0.0.0", p))
                return True
            finally:
                s.close()
        except OSError:
            return False

    if _free(preferred):
        return preferred, False
    for p in probes:
        if _free(p):
            return p, True
    return preferred, False

# 🐛 排障观测（2026-10-27）：stdout 行缓冲——live 日志实时落盘（此前块
# 缓冲+多进程交错，意图路由 print 迟迟不现=观测盲区假象）。
# windowed frozen 下 sys.stdout 可能为 None，守卫跳过（2026-10-27 崩启实锤）
try:
    if sys.stdout is not None:
        sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

app = Flask(__name__)


# ==================== M2.7 V1：中继来源识别与收紧（2026-11-01 队长榫卯裁决） ====================
# ①桥接打标：tunnel_client.handle_http_op 是 X-XJ3-Via: relay 唯一注入点（密文
# 隧道内层，手机不可伪造）；②before_request 识别打请求级标记 g.relay——
# **只收紧不放宽**：本地/LAN 请求恒 False=行为零变化；③聊天提权/裁决指令族
# 对 relay 来源一律 403；④高危端点族挂 _relay_forbidden（本机维持现状，LAN 信任）；
# ⑤relay×高危词族 → 挂起队列+本机 /approve 裁决（复刻 main 儿童锁形态）。
RELAY_VIA_HEADER = "X-XJ3-Via"   # 与 tunnel_client.RELAY_VIA_HEADER 镜像（测试锚双断言）
RELAY_VIA_VALUE = "relay"

# ---- 批48 / M4 身份透传（2026-11-07）：PC 侧签名口径 ----
# 与 _dev/relay/auth.py 的 derive_identity_sig / derive_relay_attestation
# 完全同源（同一份 master_secret），但绝不 import _dev（M1 铁律：_dev 不入库、
# 不进 exe）。三道签名链：①PC 配对签发 → ②云端验签盖章 → ③本机桥接头。
# 旧版零破坏：所有新字段/新头都可选；缺签名头或验签失败一律降级访客，
# 绝不拒连、绝不提权。
IDENTITY_ID_HEADER = "X-XJ3-Relay-Identity"
IDENTITY_SIG_HEADER = "X-XJ3-Relay-Identity-Sig"
_M4_SECRET_CACHE = {"secret": None, "tried": False}


def m4_reset_secret_cache():
    """测试/配置变更后重读密钥（生产一次加载，零每请求 IO）。"""
    _M4_SECRET_CACHE["secret"] = None
    _M4_SECRET_CACHE["tried"] = False


def _m4_secret():
    """懒加载 master_secret（与云中继同源）；缺失/损坏=None=验签失败降级访客。"""
    if _M4_SECRET_CACHE["tried"]:
        return _M4_SECRET_CACHE["secret"]
    _M4_SECRET_CACHE["tried"] = True
    try:
        import tunnel_client
        env = tunnel_client._load_env()
        # #373 机箱原则：路径三级解析（显式配置 > 随包 > 开发仓库），不再裸拼
        # 仓库绝对路径——frozen 新机器装包后也能落随包/合法渠道
        path = tunnel_client.resolve_master_secret_path(env)
        _M4_SECRET_CACHE["secret"] = tunnel_client.read_master_secret_file(path)
    except Exception:
        _M4_SECRET_CACHE["secret"] = None
    return _M4_SECRET_CACHE["secret"]


def m4_derive_identity_sig(secret, device_id, identity_id, exp):
    """配对签发的身份凭证：HMAC-SHA256(secret, device|identity|exp)。"""
    import hashlib as _hl
    import hmac as _hm
    mac = _hm.new(bytes(secret),
                  ("%s|%s|%d" % (device_id, identity_id, int(exp))).encode("utf-8"),
                  _hl.sha256)
    return mac.hexdigest()


def m4_derive_relay_attestation(secret, device_id, identity_id, account_id):
    """云端盖章口径（PC 侧复刻，用于校验服务端广播的身份）。"""
    import hashlib as _hl
    import hmac as _hm
    mac = _hm.new(bytes(secret),
                  ("%s|%s|%s" % (device_id, identity_id or "", account_id)).encode("utf-8"),
                  _hl.sha256)
    return mac.hexdigest()


def m4_derive_bridge_sig(secret, identity_id, path):
    """本机桥接头签名：绑定身份 + 请求路径，防进程外伪造与跨路径重放。"""
    import hashlib as _hl
    import hmac as _hm
    mac = _hm.new(bytes(secret),
                  ("%s|%s" % (identity_id or "", path or "")).encode("utf-8"),
                  _hl.sha256)
    return mac.hexdigest()


def m4_verify_bridge_sig(secret, identity_id, path, presented):
    """常数时间校验桥接头；密钥缺失/类型异常一律 False（绝不抛、绝不提权）。"""
    import hmac as _hm
    if not secret or not isinstance(presented, str):
        return False
    try:
        expected = m4_derive_bridge_sig(secret, identity_id, path)
    except Exception:
        return False
    return _hm.compare_digest(presented, expected)


@app.before_request
def _relay_source_mark():
    """请求级中继来源标记（V1-②）：X-XJ3-Via 精确等于 "relay" 才置 True。

    只收紧不放宽——本钩子只设标记不放行任何东西；伪造头最多让伪造者自己
    被收紧（高危端点 403），不可能换来任何放宽。"""
    try:
        via = (request.headers.get(RELAY_VIA_HEADER) or "").strip().lower()
    except Exception:
        via = ""
    g.relay = (via == RELAY_VIA_VALUE)


# ==================== P0-1 LAN 鉴权（2026-11-05 老板批复，产品化防御加固）====================
# 盲区报告实锤：app.run(0.0.0.0) LAN 内任何设备可匿名调 63 路由（含熔断开关）。
# 现行口径（2026-12-03）：LAN 概念整体拆除——鉴权门按已配对设备身份放行
# （回环免验 / 中继×已配对主设备放行 / 其余一律 403）；门无任何 env 杀开关
# （源码级锚 test_gate_has_no_env_bypass 钉死）；旧访问码/豁免清单/Cookie 全部移除。

# ── [批101] 接线标记常量（getsource 行号锚的抗污染替代，秘书 P2）──
# 背景：inspect.getsource 依赖 linecache 与模块 code object 行号一致，
# 全仓顺序中前位用例的模块污染会让取源错位（82b5c41 全仓 2 假红实锤：
# api_chat_stream 取到 _sse_frame 的 docstring、api_events 取到 except）。
# 这两个常量=「接线在位」的唯一事实源：函数改接/拆除必须同步改这里，
# 测试锚只断言常量，永不 getsource。
STREAM_WIRING = {
    # api_chat_stream 生成器内的 mesh 一句话派活接线点（批61 P0-1）：
    "chat_stream_mesh_intercept": "_mesh_stream_frames(user_msg)",
    # 旧同步拦截形态必须不在流式路径（批61 切换后的防回退锚）：
    "chat_stream_legacy_intercept": "_mesh_intent_intercept(user_msg)",
}
UI_EVENTS_WIRING = {
    # api_events SSE 帧构造形态（generate 内三处拼接，字面两字符 \n）：
    "connected_frame": '": connected\n\n"',
    "event_frame": 'yield "event: {}\n".format(ev.get',
    "data_frame": '"data: {}\n\n"',
    # 注册/注销调用在位（连接生命周期管理）：
    "subscribe_call": "ui_events.subscribe()",
    "unsubscribe_call": "ui_events.unsubscribe(q)",
}


# ==================== [M5.5 R1-2] /auth 防爆破——已随 LAN 码于 2026-12-03 拆除 ====================
# 防爆破账本/锁定查询/成败记账函数及其常量均已移除
# （调用方：/auth 路由与 LAN 门检查已删）；_auth_eq 保留——本机令牌校验仍在用。


def _auth_eq(supplied, expected):
    """常数时间比较（防时序侧信道）；任一为空一律 False。"""
    import hmac as _hm
    if not supplied or not expected:
        return False
    try:
        return _hm.compare_digest(str(supplied), str(expected))
    except Exception:
        return False


# ==================== [M5.5 R2-1] 回环本机会话令牌（2026-11-10 秘书红队）====================
# 红队事实：before_request 把 127.0.0.1 一律当 creator——本机任意普通进程
# （木马/脚本/另一个用户会话）打回环即拿到造物主权限。加固：敏感端点额外
# 要求「本机会话令牌」（Windows 凭据管理器保存，控制台页面由服务端注入，
# console.js 全局 fetch 自动带 X-XJ3-Local-Token）。
# 诚实边界：同一 Windows 用户下的恶意进程仍可读凭据/读页面拿令牌——本层
# 挡的是「跨用户进程、随手脚本、误触发客户端」，不是同用户全权恶意软件；
# 那需要 OS 级隔离/用户在场验证，属 M5.6 项。
LOCAL_TOKEN_HEADER = "X-XJ3-Local-Token"
LOCAL_TOKEN_CRED = "xiaoju3/local/session_token"
_LOCAL_TOKEN_CACHE = {"token": None, "tried": False}
LOCAL_TOKEN_SENSITIVE_PREFIXES = (
    "/api/history",            # 聊天历史=隐私，读也要令牌
    "/api/collab/send",        # 拍板总线（R4-1 写侧门禁之上的第二道）
    "/api/mesh/dispatch",
    "/api/mesh/auto_dispatch",
    "/api/fuse",
    "/api/tools",
    "/api/settings",
    "/api/desktop/skills",
    "/api/soul/backup",      # 灵魂包=全部私有状态导出（批83）
    "/api/soul/human_view",  # 灵魂包人读视图（批139）：元数据也是隐私结构
)


def _local_token(force_new=False):
    """本机会话令牌：env 优先（测试/运维）→ 凭据管理器 → 首次生成并写入。

    凭据库不可用/写入失败时保留**进程内令牌**（本次运行有效，重启即换）——
    绝不因凭据库故障让令牌门整体失效（那是假防护）。仅当连随机源都失败才
    返回 None，调用方按「本层不启用」处理，避免把控制台锁死。"""
    if force_new:
        _LOCAL_TOKEN_CACHE["tried"] = False
        _LOCAL_TOKEN_CACHE["token"] = None
    if _LOCAL_TOKEN_CACHE["tried"]:
        return _LOCAL_TOKEN_CACHE["token"]
    _LOCAL_TOKEN_CACHE["tried"] = True
    env = str(os.environ.get("XIAOJU3_LOCAL_TOKEN", "")).strip()
    if env:
        _LOCAL_TOKEN_CACHE["token"] = env
        return env
    # [批93 秘书 P1 修复] 确定性派生：token = HMAC-SHA256(master_secret,
    # "xiaoju3/local/session-token-v1")——三进程/重启后算出同值（凭据库
    # 写竞态根治），master_secret 在凭据库不可猜 → 派生值不可猜（域分隔
    # 防跨用途重放）。派生失败回退进程内随机（本层仍生效）并写事件库
    # （不再 except 静默——失败必须留痕，秘书口径）。
    try:
        import hmac as _hmac
        import hashlib as _hashlib
        from tunnel_client import (read_master_secret_file,
                                   resolve_master_secret_path)
        secret = read_master_secret_file(resolve_master_secret_path())
        if secret:
            tok = _hmac.new(secret, b"xiaoju3/local/session-token-v1",
                            _hashlib.sha256).hexdigest()[:32]
            _LOCAL_TOKEN_CACHE["token"] = tok
            return tok
        raise RuntimeError("master_secret 缺失——无法派生本机令牌")
    except Exception as e:
        import secrets as _secrets
        tok = _secrets.token_urlsafe(24)
        _LOCAL_TOKEN_CACHE["token"] = tok
        try:
            with open(os.path.join(paths.DATA_ROOT, "agent_events_fallback.jsonl"),
                      "a", encoding="utf-8") as _f:
                import json as _json
                _f.write(_json.dumps({
                    "timestamp": __import__("datetime").datetime.now(
                    ).isoformat(timespec="seconds"),
                    "level": "WARN", "category": "system",
                    "action": "local_token_derive_fallback",
                    "target": "session_token", "result": "in_process_only",
                    "details": {"cause": str(e)[:120]}},
                    ensure_ascii=False) + chr(10))
        except Exception:
            pass
        return tok


def _local_token_required(path):
    """该路径是否属「回环敏感端点」集合。"""
    p = path or ""
    return any(p.startswith(x) for x in LOCAL_TOKEN_SENSITIVE_PREFIXES)


@app.before_request
def _local_token_guard():
    """回环敏感端点令牌门（R2-1）：只作用于回环，不碰中继/LAN 既有链路。

    注册在鉴权门 before_request 之后，身份已注入；令牌不可用（非 Windows/无凭据库）
    时本层不启用并在事件库留痕一次，绝不静默假装有防护。"""
    try:
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return None
        # 中继桥接请求也从回环进来（X-XJ3-Via: relay）——它有独立的云端盖章+
        # 桥接签名门禁，绝不能拿本机令牌去卡它，否则手机拉历史/派活全 403。
        if (request.headers.get(RELAY_VIA_HEADER) or "").strip().lower() \
                == RELAY_VIA_VALUE:
            return None
        if not _local_token_required(request.path):
            return None
        tok = _local_token()
        if not tok:
            return None
        if _auth_eq(request.headers.get(LOCAL_TOKEN_HEADER) or "", tok):
            return None
        return jsonify({"code": 403,
                        "error": "本机敏感操作需要会话令牌（控制台页面会自动携带）；"
                                 "令牌丢失请重启电脑端重新生成"}), 403
    except Exception:
        # 令牌链异常=宁可拒（fail-closed）：此分支只覆盖回环敏感端点，
        # 且报错给出恢复指引，不会把整个控制台锁死。
        return jsonify({"code": 403,
                        "error": "本机令牌校验异常，已按拒绝处理；请重启电脑端"}), 403



@app.before_request
def _auth_gate():
    """P0-1 鉴权门：回环/隧道内层免验；其余必须带码（头/cookie）。

    只挡不放：豁免清单外未带码一律 401+人话指引（/auth?code= 引导浏览器
    一键通过）。本地 127.0.0.1 与隧道来源（X-XJ3-Via=relay，加密内层
    不可伪造）恒放行——单机自用体验零变化（报告口径）。"""
    # [批47] 请求级身份注入（铁血纪律 2）——置于所有早退之前：
    # 回环=本机主控（造物主登录态）；隧道=云端盖章+本机桥签；LAN=四头
    # HMAC 凭证（[F1 根治] 明文 XIAOJU3_CREATOR_ID 内部凭证通道已摘除，
    # LAN 明文头不再被消费，一律访客）。注入 identity_manager 上下文
    # （[批47c] ContextVar 按上下文隔离）——聊天链 console_cloud_chat
    # 据此注入"用户XUN"或访客提示词；QQ 链无上下文=一律访客。
    try:
        from agent_state import identity_manager as _idm
        _via = (request.headers.get(RELAY_VIA_HEADER) or "").strip().lower()
        if _via == RELAY_VIA_VALUE:
            # [批48 / M4] 隧道来源：桥接请求虽从 127.0.0.1 进来，但绝不能
            # 沿用「回环=造物主」——身份必须由云端盖章后经本机桥接签名保护。
            # 旧手机无凭证=签空身份 → resolve_relay("") 访客；伪造/缺签名
            # 一律访客。只收紧不放宽，且不改变连接生命周期。
            _relay_ident = (request.headers.get(IDENTITY_ID_HEADER) or "").strip()
            _relay_sig = request.headers.get(IDENTITY_SIG_HEADER) or ""
            _sig_ok = m4_verify_bridge_sig(_m4_secret(), _relay_ident,
                                           request.path, _relay_sig)
            _ident_snap = (_idm.resolve_relay(_relay_ident) if _sig_ok
                           else _idm.resolve_relay(""))
        elif request.remote_addr in ("127.0.0.1", "::1"):
            _ident_snap = _idm.CREATOR_ID
        else:
            # [批48 / M4] LAN 直连手机：验配对签发的身份凭证四头
            # （identity_id/sig/exp/device，HMAC 绑定 device_id 与有效期）；
            # 验过才信任身份，否则一律访客（[F1 根治] 旧明文凭证 fallback
            # 已摘除——不再有「不匹配任何凭证」的例外通道）。
            _lan_ident = ""
            try:
                import hmac as _hm
                _lid = (request.headers.get("X-XJ3-Identity-Id") or "").strip()
                _lsig = request.headers.get("X-XJ3-Identity-Sig") or ""
                _lexp = int(request.headers.get("X-XJ3-Identity-Exp") or "0")
                _ldev = (request.headers.get("X-XJ3-Identity-Device") or "").strip()
                _lsec = _m4_secret()
                if (_lsec and _lid and _ldev and _lexp > int(time.time())
                        and _hm.compare_digest(
                            _lsig, m4_derive_identity_sig(_lsec, _ldev, _lid, _lexp))
                        and not (_lid.startswith("CONSOLE-")
                                 and _lid in _CONSOLE_REVOKED)):
                    _lan_ident = _lid
                    if _lid.startswith("CONSOLE-"):
                        g.console_device = _lid
            except Exception:
                _lan_ident = ""
            if _lan_ident:
                _ident_snap = _idm.resolve_relay(_lan_ident)
            else:
                # [F1 根治，2026-11-10] 旧内部凭证通道（XIAOJU3_CREATOR_ID
                # 明文 Header）整体摘除：LAN 分支不再消费任何明文身份头。
                # 原因：CREATOR_ID 默认值 ID-000001 静态可猜（.env.example
                # 公开样例值），LAN 内任何人发同名头即越权 creator——
                # 且全仓无任何合法发送方（console.js/mobile_app.js 零引用，
                # l0_agent 只发 X-Auth，手机走四头 HMAC 通道，回环走
                # 上方 elif 恒 creator）。合法 creator-over-LAN 仍走上方
                # 四头签名分支；此处 fail-closed 一律访客（不匹配任何
                # 凭证 → _guest_id 持久绑定，与既有访客黑洞同语义）。
                _ident_snap = _idm.resolve_internal("")
        _idm.set_current_identity(_ident_snap)
        # [批47c] 每请求捕获一份独立上下文快照存 flask.g（werkzeug 请求
        # 级隔离）。流式 generator 在别的线程执行，其两个 runner 用该快照
        # 的副本恢复身份——彻底替代旧的模块级全局 _SNAPSHOT（并发串号根因）。
        g.xj3_identity_ctx = _idm.capture_identity_context()
    except Exception:
        pass
    # ---- 鉴权门（2026-12-03 重写：按已配对设备身份，废除来源歧视）----
    # ① /health → 豁免（探活不泄内容）
    # ② 中继来源（含隧道内层经回环转发）→ 只有已配对主设备放行；
    #    **必须先于回环判断**——隧道转发 REMOTE_ADDR=127.0.0.1，
    #    先判回环会把中继访客当本机放行（2026-12-03 自查实锤洞）
    # ③ 真回环（本机控制台/桌面端直连）→ 放行
    # ④ 其它一切来源 → 403（fail-closed，异常也拒）
    if request.path == "/health":
        return None
    # [批206f②] /console 页面与静态资源豁免：B 机浏览器未配对时也要能
    # 加载到配对门页面本身（API 仍受鉴权门约束，豁免不含任何 /api/ 路径）
    if request.method == "GET" and (
            request.path == "/console"
            or request.path.startswith("/console/")
            or request.path.startswith("/assets/")):
        return None
    # [批206f②] /api/console/pair 豁免：B 机输码换凭证的必经入口
    # （自身靠 6 位码一次性 + TTL 300s 保护，无凭证也能安全调用）
    if request.method == "POST" and request.path == "/api/console/pair":
        return None
    if getattr(g, "relay", False):
        try:
            from agent_state import identity_manager as _idm
            from agent_state.identity_manager import is_creator
            ident = _idm.current_identity(default_guest=False)
            if ident and is_creator(ident):
                return None   # 中继 × 已配对主设备 → 放行
        except Exception:
            pass   # fail-closed：身份模块异常=拒
        return jsonify({"code": 403,
                        "error": "需要已配对的设备身份——请先完成手机配对，"
                                 "或在电脑端控制台操作"}), 403
    if request.remote_addr in ("127.0.0.1", "::1"):
        return None
    # [批206f②] Console 角色白名单层：B 机浏览器（另一台电脑）只读看板
    # 与聊天收发；越权一律 403 + 人话。白名单写死常量，fail-closed。
    console_dev = getattr(g, "console_device", None)
    if console_dev:
        _allowed_exact = {
            ("GET", "/api/health"), ("GET", "/api/status"),
            ("GET", "/api/history"), ("GET", "/api/todos"),
            ("GET", "/api/devices"), ("GET", "/api/duty/today"),
            ("GET", "/api/persona/state"), ("GET", "/api/route/status"),
            ("GET", "/api/events"),
            ("POST", "/api/chat"), ("POST", "/api/todos/collapsed_groups"),
        }
        _allowed_prefix = (("/api/history", ("GET",)),
                           ("/console", ("GET",)),
                           ("/assets/", ("GET",)))
        _pair = (request.method, request.path)
        if _pair in _allowed_exact or any(
                request.path.startswith(px) and request.method in ms
                for px, ms in _allowed_prefix):
            return None
        return jsonify({"code": 403,
                        "error": "该操作需要电脑端身份——B 机浏览器（Console）"
                                 "仅可查看看板与聊天，如需此操作请在电脑端"
                                 "控制台执行"}), 403
    return jsonify({"code": 403,
                    "error": "需要已配对的设备身份——请先完成手机配对，"
                             "或在电脑端控制台操作"}), 403


# ---- /auth 路由与 LAN 访问码已于 2026-12-03 整体拆除（老板令：只留跨网络一条路）----


def _relay_paired_creator():
    """中继来源 × 已配对主设备身份 → True（按身份放行的唯一判据）。

    桥签已在 before_request 验过（m4_verify_bridge_sig，伪造/缺签一律
    降级访客）；此处只认 CREATOR_ID——访客（ID-G-*）与未验签一律
    False，fail-closed。（2026-12-03 老板令：废除「中继来源一票否决」
    的来源歧视——手机配对后走中继与走局域网同权。）"""
    if not getattr(g, "relay", False):
        return False
    try:
        from agent_state import identity_manager as _idm
        from agent_state.identity_manager import is_creator
        ident = _idm.current_identity(default_guest=False)
    except Exception:
        return False
    return bool(ident) and is_creator(ident)


def _relay_forbidden(fn):
    """（2026-12-03 改版·老板令「删掉局域网来源歧视」）中继端点守门：
    按「已配对、已验签设备」放行——不再按来源一票否决。
    - 本机/LAN：维持现状（原路径全通）
    - 中继 × 已配对主设备（桥签已验 + CREATOR_ID）：放行
    - 中继 × 访客/未验签：403（文案不含「局域网」三字）
    提权/裁决族另有 _relay_elevation_* 独立门（中继仍禁——物理熔断，
    不随本门放开）；中继×危险词族另有挂起裁决队列（儿童锁同款）。"""
    @functools.wraps(fn)
    def _relay_guard(*args, **kwargs):
        if not getattr(g, "relay", False):
            return fn(*args, **kwargs)
        if _relay_paired_creator():
            return fn(*args, **kwargs)
        return jsonify({"code": 403,
                        "error": "该操作需要已配对的设备身份——请先完成手机"
                                 "配对，或在电脑端控制台操作"}), 403
    return _relay_guard


# V1-③：提权指令族（/register //lv4_auth //sudo //coder_auth）+裁决族（/approve
# //deny——中继不得自批挂起请求）。词边界收紧防 /registerX 误伤。
_RELAY_ELEVATION_RE = re.compile(
    r"^/(register|lv4_auth|sudo|coder_auth|approve|deny)(\s|$)")


def _relay_elevation_denied(user_msg):
    """V1-③纯判定：中继来源×提权/裁决指令族 → True（调用方回 403）。"""
    if not getattr(g, "relay", False):
        return False
    return bool(_RELAY_ELEVATION_RE.match((user_msg or "").strip()))


def _relay_elevation_403():
    """V1-③统一回包：403+人话（绝不静默——手机端能看见原因）。"""
    return jsonify({"code": 403,
                    "error": "提权/裁决指令不允许来自中继连接——中继只能聊天，"
                             "请在电脑端控制台操作"}), 403


# ---- V1-⑤：中继高危挂起队列（复刻 main.py 儿童锁 _pending_child_requests 形态）----
_pending_relay_requests = {}       # token -> {"message","expires"}；单队列（clear 后单槽）
RELAY_PENDING_TTL = 300            # 5 分钟裁决窗（儿童锁 CHILD_LOCK_REQUEST_TTL 同口径）


def _relay_pending_suspend(user_msg):
    """中继×高危词族命中 → 挂起（单队列：新请求顶掉旧请求，儿童锁同款）。

    危险词判定复用 brain._danger_cloud_hit 纯函数（删/文件/桌面/系统等族）；
    返回挂起提示文案（调用方以单帧 done / JSON 返回，绝不执行）。"""
    import random as _random
    token = f"{_random.randint(0, 999999):06d}"
    while token in _pending_relay_requests:
        token = f"{_random.randint(0, 999999):06d}"
    _pending_relay_requests.clear()   # 单队列：同一时刻一个请求（main.py:535 同款）
    _pending_relay_requests[token] = {
        "message": user_msg,
        "expires": time.time() + RELAY_PENDING_TTL,
    }
    print(f"🔒 [M2.7] 中继高危请求已挂起（token={token}）：{user_msg[:60]!r}"
          "——请在本机控制台 /approve 或 /deny 裁决")
    try:   # 本地气泡通知（ui_events bus_reply 先例；失败仅打印不影响主链）
        import ui_events
        ui_events.publish("bus_reply",
                          reply=f"🔒 中继高危请求待审批（5 分钟内有效）：{user_msg[:60]}",
                          source="🔒 审批")
    except Exception:
        pass
    return ("🔒 该操作包含高危动作，已挂起待审批——请在本机电脑端控制台发送 "
            "/approve（批准）或 /deny（拒绝）裁决，5 分钟内有效。")


def _relay_pending_adjudicate(user_msg):
    """本机 /approve //deny 裁决中继挂起请求（V1-⑤；中继来源已在 chat 端 403）。

    命中返回回复文本；非裁决指令或队列空返回 None（调用方继续走儿童锁等
    既有链路——两队列互不干扰，先中继后儿童锁）。"""
    text = (user_msg or "").strip()
    if text not in ("/approve", "/deny"):
        return None
    entry = next(iter(_pending_relay_requests.values()), None) \
        if _pending_relay_requests else None
    if entry is None:
        return None   # 队列空 → 让儿童锁链路接手（其自带"当前没有待确认请求"文案）
    _pending_relay_requests.clear()   # 单队列：裁决即清空（main.handle_child_command 同款）
    if text == "/deny":
        print("🔒 [M2.7] 本机已拒绝中继挂起请求。")
        return "✅ 已拒绝该中继挂起请求。"
    if time.time() > entry["expires"]:
        return "❌ 中继挂起请求已超时（5 分钟），已自动拒绝。"
    msg = entry["message"]
    print(f"🔒 [M2.7] 本机已批准中继挂起请求，以主人级执行：{msg[:60]!r}")
    try:   # 批准=主人级代为执行（main.handle_child_command /approve 同款临时提权）
        pm = main.permission_manager
        prev = pm.current_level
        try:
            pm.current_level = "Lv.4"
            result = smart_ask(msg, [], user_id="owner")
        finally:
            pm.current_level = prev
        reply = result[0] if isinstance(result, tuple) else result
    except Exception as e:
        print(f"⚠️ [M2.7] 中继挂起请求执行异常: {e}")
        return f"⚠️ 已批准但执行出错：{e}"
    return f"✅ 已批准并执行中继请求「{msg[:40]}」：{sanitize_for_web(reply)}"





def _is_tailscale_ip(ip):
    """100.64.0.0/10（CGNAT 段，Tailscale 所用）判定——纯函数，供测试锚。"""
    try:
        parts = [int(x) for x in ip.split(".")]
    except (ValueError, AttributeError):
        return False
    return len(parts) == 4 and parts[0] == 100 and 64 <= parts[1] <= 127


def _psutil_tailscale_ips():
    """网卡枚举出全部 Tailscale 段地址（psutil 在 xiaoju3.spec:152；
    库缺席/异常 → 空列表，绝不抛）。"""
    try:
        import psutil
        import socket
        out = []
        for _iface, addr_list in (psutil.net_if_addrs() or {}).items():
            for a in addr_list:
                if a.family == socket.AF_INET and _is_tailscale_ip(a.address):
                    if a.address not in out:
                        out.append(a.address)
        return out
    except Exception:
        return []


def _local_lan_ips():
    """本机候选地址列表（配对/直连用；返回结构与语义不变，仍是 IP 字符串列表）。

    批T23：Tailscale（100.64.0.0/10）地址显式收集并**排最前**——手机端逐个
    探活自动挑通，tailnet 优先；Tailscale 未开时收集结果与旧版完全一致。
    """
    tailscale = _psutil_tailscale_ips()
    ips = []
    seen = set(tailscale)
    s = None
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and primary not in seen:
                seen.add(primary)
                ips.append(primary)
        except Exception:
            pass
        try:
            host_addrs = {a[4][0] for a in
                          socket.getaddrinfo(socket.gethostname(), None,
                                             socket.AF_INET)}
            for a in sorted(host_addrs):
                if (not a.startswith("127.") and a not in seen
                        and not a.endswith(".1")):
                    seen.add(a)
                    ips.append(a)
        except Exception:
            pass
    finally:
        if s:
            s.close()
    if not ips:
        ips = ["127.0.0.1"]
    return tailscale + ips


# 🚨 紧急熔断（第一期 P2，2026-11-04 老板令）：一键切断云端连接 +
# 主动行为 + 带副作用执行器，只留本地对话。状态持久化
# agent_state/emergency_fuse.json（跨重启生效，显式 reset 才恢复）。
@app.route('/api/fuse', methods=['GET'])
def api_fuse_status():
    import emergency_fuse
    return jsonify({"code": 200, "data": emergency_fuse.status()})


@app.route('/api/archive/status', methods=['GET'])
def api_archive_status():
    """归档调度器状态（批T18）：上次跑的时间/成败/原因/补跑与否，全可读。"""
    import archive_scheduler
    return jsonify({"code": 200, "data": archive_scheduler.status()})


# ==================== 托盘退出全链闭环（2026-11-05 老板令：假死修复）====================
# 病根：托盘在 launcher 层，退出只杀 5003——desktop 窗口进程（父进程）
# 的监督线程发现"后端死了"自动 respawn 5003（60s 内 3 次）→ 用户看到
# "退出后后台还活着"的假死。修复：托盘退出先打本端点 → desktop 收到
# 置位 quitting 走既有 quit_app 全退链（关窗+停监督+杀后端+NapCat）。
_QUIT_FLAG_FILE = os.path.join(AGENT_STATE_DIR, ".desktop_quit_requested")


@app.route('/api/desktop/quit', methods=['POST'])
def api_desktop_quit():
    """托盘退出信号转发（launcher→5003→desktop 三进程链）。

    机制：落 flag 文件（desktop 监督线程 2s 轮询消费）——不走 HTTP 直
    推 desktop（desktop 无监听端口，它是 webview 客户端）。desktop 收到
    后=quit_app(full_exit) 等价语义：关窗→finally 链全清（含 NapCat）。
    端点只落文件立即 202（托盘不等 desktop——launcher 随后自杀即达）。
    """
    try:
        os.makedirs(AGENT_STATE_DIR, exist_ok=True)
        with open(_QUIT_FLAG_FILE, "w", encoding="utf-8") as f:
            f.write(__import__("time").strftime("%Y-%m-%d %H:%M:%S"))
        return jsonify({"code": 202, "data": {"queued": True}}), 202
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)[:80]}), 500


@app.route('/api/fuse', methods=['POST'])
def api_fuse_toggle():
    import emergency_fuse
    body = request.get_json(silent=True) or {}
    action = str(body.get("action", "")).strip()
    if action == "trip":
        payload = emergency_fuse.trip(body.get("reason") or "老板一键熔断")
        # 断云连接：停隧道守护线程（单例 stop 后可重启，reset 时重拉）
        try:
            import tunnel_client
            tunnel_client.stop_background(timeout=5.0)
        except Exception as _tc_e:
            print(f"🚨 [fuse] 隧道停止异常（熔断仍生效）: {_tc_e}")
        print(f"🚨 [fuse] 紧急熔断已按下：reason={payload.get('reason')}")
        return jsonify({"code": 200, "data": payload})
    elif action == "reset":
        payload = emergency_fuse.reset()
        # 复位后重拉隧道（XIAOJU3_TUNNEL_ENABLED=1 时；幂等安全）
        try:
            import tunnel_client
            tunnel_client.start_background()
        except Exception as _tc_e:
            print(f"🚨 [fuse] 隧道重启异常（不影响复位）: {_tc_e}")
        print("🚨 [fuse] 紧急熔断已解除")
        return jsonify({"code": 200, "data": payload})
    return jsonify({"code": 400, "error": "action 须为 trip/reset"})


def _build_phone_entry(phone_paired, peer):
    """手机条目构造（批T24）：online=中继侧有活跃会话（peer 含 device）。

    配对与在线分开表述：配对了但没连接=「已配对（当前未连接）」，不是「未配对」；
    中继在线=经云端中继在线（LAN 直连暂无独立心跳源，后续接入再分）。"""
    online = bool(peer and peer.get("device"))
    base = {"id": "phone-app", "name": "手机端", "kind": "phone",
            "source": "pairing"}
    if online:
        since = float(peer.get("since") or 0)
        base.update({"online": True, "net": "relay",
                     "stale": max(0, int(time.time() - since)) if since else 0,
                     "detail": "已配对，经云端中继在线"})
        return base
    base.update({"online": False, "stale": -1})
    if phone_paired:
        base.update({"net": "paired", "detail": "已配对（当前未连接）"})
    else:
        base.update({"net": "unpaired", "detail": "未配对"})
    return base


@app.route('/api/devices')
def api_devices():
    """设备状态全景图（S1-2，2026-11-04 老板令）：三源合一。

    数据源：
    1. agent_state/l0_heartbeat.json —— 心跳设备（香橙派等 L0 哨兵），
       stale 秒数=now-last_seen，>90s 判离线（基础间隔 30s × 3 跳容差）；
    2. tunnel_client 单例 —— PC↔云端隧道连接态（在线=中继链路活）；
    3. .env relay 配对键 —— 手机端配对配置（配置在=已配对，连接状态
       经隧道代理，单独标注）；
    另含 PC 本机（dashboard 进程自身，天然在线）。
    """
    import json as _json

    now = int(time.time())
    devices = []

    # PC 本机（控制台宿主）
    devices.append({
        "id": "pc-console", "name": "PC 主控", "kind": "pc",
        "online": True, "source": "local",
        "net": "lan", "stale": 0, "detail": "控制台宿主进程",
    })

    # 隧道（PC↔云端中继）：is_running()=守护线程活（公开 API）
    try:
        import tunnel_client as _tc
        t_online = bool(_tc.is_running())
        devices.append({
            "id": "cloud-tunnel", "name": "云端中继隧道", "kind": "tunnel",
            "online": t_online, "source": "tunnel",
            "net": "wan" if t_online else "down",
            "stale": 0 if t_online else -1,
            "detail": "守护线程运行中" if t_online else "未启动/未配置",
        })
    except Exception:
        devices.append({
            "id": "cloud-tunnel", "name": "云端中继隧道", "kind": "tunnel",
            "online": False, "source": "tunnel", "net": "down",
            "stale": -1, "detail": "模块未加载",
        })

    # 手机（relay 配对配置 + 隧道会话实况）
    phone_paired = False
    peer = None
    try:
        import tunnel_client as _tc2
        merged = _tc2._load_env(None)   # 与隧道线程同一条 env 链（批T25）
        for k in ("XIAOJU3_RELAY_URL", "XJ3_RELAY_URL"):
            if (merged.get(k) or "").strip():
                phone_paired = True
                break
        if (merged.get("XIAOJU3_TUNNEL_ENABLED") or "").strip() == "1":
            phone_paired = True   # 批T25：中继开关开着=配对通道已建立
        peer = _tc2.connected_peer()
    except Exception:
        peer = None
    devices.append(_build_phone_entry(phone_paired, peer))

    # 心跳设备（香橙派 L0 哨兵等）
    try:
        with open(L0_HEARTBEAT_FILE, encoding="utf-8") as f:
            records = _json.load(f)
    except (OSError, ValueError):
        records = {}
    for dev, info in records.items():
        last_seen = int(info.get("last_seen") or 0)
        stale = now - last_seen if last_seen else -1
        net_ok = bool(info.get("net_ok"))
        kind = "orangepi" if "orange" in dev.lower() else "device"
        name = "香橙派哨兵" if kind == "orangepi" else dev
        devices.append({
            "id": dev, "name": name, "kind": kind,
            "online": 0 <= stale <= 90,
            "source": "heartbeat",
            "net": ("wan-ok" if net_ok else "wan-down") if 0 <= stale <= 90
                    else ("offline" if stale > 90 else "unknown"),
            "stale": stale,
            "level": info.get("level", "L0"),
            "caps": info.get("caps") or [],
            "detail": (f"外网{'正常' if net_ok else '异常'}，"
                       f"心跳 {stale}s 前" if stale >= 0 else "无心跳记录"),
        })

    return jsonify({"code": 200, "data": {
        "ts": now, "devices": devices}})


@app.route('/api/pairing/info')
def api_pairing_info():
    """手机 APK 扫码配对信息（2026-10-29 队长拍板"干掉手输 URL"）：
    返回本机局域网 IP 候选与后端端口——桌面端据此生成配对二维码。"""
    return jsonify({"code": 200,
                    "data": {"ips": _local_lan_ips(), "port": 5003}})


# ==================== M2.2 中继配对（公网隧道扫码直配，2026-11-01） ====================
# 队长令"电脑点开二维码→手机一扫全自动"：手机扫 xj3relay 码即领养
# device_id+token 写入四个 xj3_relay_* 键并自动开中继——免手输 token。

# 云中继服务器 TLS 证书 SHA-256 指纹（colon-hex 大写，32B）——手机端 wss
# 自签直连的核对锚（载荷契约 v1 的 fp 字段）。
# 2026-12-05 批201（老板令「防隐私泄露第一」）：指纹不再写死在源码里——写死的
# 指纹是开发者那台中继的身份标识，随源码/包外发即泄露。改为运行期从随包证书
# 文件现算（与 master_secret 同目录的 relay_cert.pem，三级路径解析同
# tunnel_client）。证书轮换无需改代码；找不到/算不出 → 空串（手机端对空 fp
# 宽容：String(doc.fp || '')），绝不因此 500。
_RELAY_CERT_FP_CACHE = {"fp": None, "tried": False}


def relay_server_cert_fingerprint():
    """云中继证书 SHA-256 指纹（colon-hex 大写）；算不出返回空串。"""
    if _RELAY_CERT_FP_CACHE["tried"]:
        return _RELAY_CERT_FP_CACHE["fp"] or ""
    _RELAY_CERT_FP_CACHE["tried"] = True
    fp = ""
    try:
        import base64 as _b64
        import hashlib as _hl
        import re as _re
        import tunnel_client as _tc
        env = _tc._load_env()
        secret_path = _tc.resolve_master_secret_path(env)
        cert_path = os.path.join(os.path.dirname(secret_path), "relay_cert.pem")
        if not os.path.exists(cert_path):
            cert_path = _tc.DEV_RELAY_CERT
        with open(cert_path, encoding="utf-8", errors="replace") as f:
            pem = f.read()
        # 兼容 UTF-16 编码的 PEM（历史上板端证书曾以 UTF-16 落盘）
        if "\x00" in pem:
            pem = pem.replace("\x00", "")
        m = _re.search(
            r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----",
            pem, _re.S)
        if m:
            der = _b64.b64decode(_re.sub(r"\s", "", m.group(1)))
            digest = _hl.sha256(der).hexdigest().upper()
            fp = ":".join(digest[i:i + 2] for i in range(0, 64, 2))
    except Exception:
        fp = ""
    _RELAY_CERT_FP_CACHE["fp"] = fp
    return fp


def relay_reset_cert_fp_cache():
    """测试/证书轮换后重算。"""
    _RELAY_CERT_FP_CACHE["fp"] = None
    _RELAY_CERT_FP_CACHE["tried"] = False


# 载荷契约 v1：{"v":1,"type":"xj3relay",url,account,device_id,token,fp}
RELAY_PAIRING_PAYLOAD_VERSION = 1
RELAY_PAIRING_PAYLOAD_TYPE = "xj3relay"
# ---- M2.4 任务①（2026-11-01）：6 位数字配对码（云端暂存，手机输入取载荷）----
# 码=TTL 300s 一次性消费；云端不可达降级 pair_code=None 二维码照旧。
RELAY_PAIR_ADMIN_SALT = "PAIR-ADMIN"   # 管理令牌 salt（镜像 _dev/relay/server.py
                                       # PAIR_ADMIN_SALT——测试锚双断言防漂移）
RELAY_PAIR_CODE_HTTP_TIMEOUT = 6.0     # 云端暂存 POST 超时（不可达快速降级）


def _generate_pair_code():
    """6 位数字配对码（secrets 均匀采样 0..999999，前导零允许——队长契约）。"""
    import secrets as _secrets
    return "%06d" % _secrets.randbelow(1000000)


def _pair_code_post_json(url, body, headers, ssl_ctx, timeout):
    """薄运输层：POST JSON → (status, parsed_json)；网络/解析异常向上抛。

    独立成函数 = 测试 mock 锚（tests/test_relay_pairing.py mock 云侧零网络）。
    """
    import json as _json
    import urllib.request as _urllib_request
    req = _urllib_request.Request(url, data=_json.dumps(body).encode("utf-8"),
                                  headers=headers, method="POST")
    with _urllib_request.urlopen(req, context=ssl_ctx, timeout=timeout) as resp:
        return resp.status, _json.loads(resp.read().decode("utf-8"))


def _push_pair_code_to_cloud(env, ws_url, secret, payload):
    """把配对载荷暂存云端 /pair/<6位码>（M2.4 任务①）。成功返回码字符串。

    流程：生成 6 位码 → 管理令牌=SHA256(secret||PAIR-ADMIN)（云侧 server.py
    token_matches 同口径）→ wss://→https:// 拼 POST 地址 → CA=XIAOJU3_TUNNEL_
    CAFILE（resolve_cafile_path 三级解析，tunnel_client cafile 同款信任锚）
    → POST。任何失败抛异常由调用方降级（pair_code=None 不阻塞）。
    """
    import ssl as _ssl
    import tunnel_client   # 与 /api/relay/pairing 主流程同一条延迟导入链
    code = _generate_pair_code()
    admin_token = tunnel_client.derive_register_token(secret, RELAY_PAIR_ADMIN_SALT)
    https_url = re.sub(r"(?i)^wss://", "https://", ws_url.rstrip("/")) \
        + "/pair/" + code
    headers = {"Content-Type": "application/json", "X-Relay-Token": admin_token}
    ssl_ctx = None
    if https_url.startswith("https://"):
        # #373 机箱原则：三级解析（显式 > 随包 > 开发仓库），不再裸拼仓库路径
        cafile = tunnel_client.resolve_cafile_path(env)
        if cafile:
            ssl_ctx = _ssl.create_default_context(cafile=cafile)
            ssl_ctx.check_hostname = False   # IP 直连自签：信任锚=cafile 文件本身
    status, resp = _pair_code_post_json(https_url, payload, headers, ssl_ctx,
                                        RELAY_PAIR_CODE_HTTP_TIMEOUT)
    if status != 200 or not (isinstance(resp, dict) and resp.get("ok")):
        raise ValueError("云端 /pair 暂存被拒: status=%s resp=%r" % (status, resp))
    return code


@app.route('/api/relay/pairing')
@_relay_forbidden
def api_relay_pairing():
    """中继配对二维码载荷 + 6 位配对码（M2.2 任务① + M2.4 任务①）。

    签发流程：读 master_secret（XIAOJU3_TUNNEL_SECRET 指向的文件，resolve_
    master_secret_path 三级解析——显式配置 > 随包 > 开发仓库 _dev/relay/
    secret.key，与云中继服务器同源）→ 签发
    device_id=PHONE-XXXX（4 hex 大写随机）→ token=SHA256(secret||device_id)
    （tunnel_client.derive_register_token，_dev/relay/auth.py 同口径）→
    组装载荷契约 v1 JSON。每次调用重新随机签发（旧 device_id/token 不失效：
    派生无状态，服务器端 token_matches 对任何历史签发对恒通过——同编号
    同 token 幂等）。

    M2.4 增量：载荷组好后另生成 6 位数字码（前导零允许）POST 云端
    /pair/<code> 暂存（TTL 300s 一次性消费），响应 data 加 pair_code 字段；
    云端不可达/拒绝 → pair_code=None 且二维码载荷七字段照旧（降级不阻塞——
    二维码路径零改动）。QR 载荷仍=七字段（前端剥离 pair_code 后再编 QR）。

    🔴 安全：master_secret 与 relay_crypto 内部字段绝不进响应——返回体只含
    载荷七字段 + pair_code；token 只在后端算（密钥永不进前端）。

    绝不 500（collab 端点先例）：全包 try——secret 缺失/损坏等一切异常
    → 503 + 中文人话 error，前端显示原因不白块（云端暂存失败不在 503 之列，
    走 pair_code=None 降级）。
    """
    import secrets as _secrets
    try:
        import tunnel_client   # 延迟导入：隧道模块不进仪表盘启动 import 链
        env = tunnel_client._load_env()   # os.environ 优先 + 生产 .env 兜底（与隧道线程同一条 env 链——手机与 PC 必落同一 account 才能互相看见）
        # #373 机箱原则：三级解析（显式配置 > 随包 > 开发仓库），不再裸拼仓库绝对路径
        secret_path = tunnel_client.resolve_master_secret_path(env)
        secret = tunnel_client.read_master_secret_file(secret_path)
        url = env.get("XIAOJU3_TUNNEL_URL") or tunnel_client.DEFAULT_URL
        # account 缺省 xiaoju：手机端缺省账户（mobile.html RELAY.accountId）
        # 历史口径（tunnel_run.bat 已退役归档 _dev/attic——2026-11-02 架构改进程内自启）；配了 env 则双端同源解析。
        account = env.get("XIAOJU3_TUNNEL_ACCOUNT") or "xiaoju"
        # 手机配对端点：设备号恒 PHONE- 前缀（Console 走专用端点
        # /api/console/pairing_code，两通道分开；批T6 修 NameError——
        # 此处原引用了不存在的 device_type 致端点恒 503）
        device_id = "PHONE-" + _secrets.token_hex(2).upper()
        token = tunnel_client.derive_register_token(secret, device_id)
        # S1-1 TTL（2026-11-04 老板批复：默认 7 天 + A 口径降级）：
        # 签发短时凭证随载荷下发——手机领养落 localStorage，register 附带；
        # 服务器优先校验 ttl，过期 fallback 长期 token（日常使用不掉线）。
        # 派生口径与 _dev/relay/auth.py derive_ttl_token 完全一致：
        # SHA256(master_secret || device_id || str(ttl_exp))
        ttl_days = int(env.get("XIAOJU3_TUNNEL_TTL_DAYS") or 7)
        ttl_exp = int(time.time()) + ttl_days * 86400
        import hashlib as _hl
        ttl_token = _hl.sha256(
            secret + device_id.encode("utf-8")
            + str(ttl_exp).encode("ascii")).hexdigest()
        # [批48 / M4] 身份凭证（载荷契约 v2 的三个可选字段）：PC 用
        # master_secret 给本机 CREATOR_ID 签发，手机领养后随 register/HTTP
        # 携带，云端验签、盖章透传回 PC。旧手机不认识这三键=忽略，零破坏；
        # 密钥本身绝不进载荷。identity_exp 复用 ttl_exp（同 7 天窗口）。
        from agent_state import identity_manager as _idm
        _identity_id = _idm.CREATOR_ID
        _identity_exp = int(ttl_exp)
        _identity_sig = m4_derive_identity_sig(
            secret, device_id, _identity_id, _identity_exp)
        payload = {"v": RELAY_PAIRING_PAYLOAD_VERSION,
                   "type": RELAY_PAIRING_PAYLOAD_TYPE,
                   "url": url, "account": account,
                   "device_id": device_id, "token": token,
                   "ttl_token": ttl_token, "ttl_exp": ttl_exp,
                   "identity_id": _identity_id,
                   "identity_sig": _identity_sig,
                   "identity_exp": _identity_exp,
                   "fp": relay_server_cert_fingerprint()}
        # —— M2.4: 云端暂存 6 位码（失败降级 pair_code=None，二维码照旧）——
        pair_code = None
        try:
            pair_code = _push_pair_code_to_cloud(env, url, secret, payload)
        except Exception as push_err:
            print("[relay-pairing] 云端 /pair 暂存降级（pair_code=None，"
                  "二维码照旧）: %r" % push_err)
        data = dict(payload)
        data["pair_code"] = pair_code
        return jsonify({"code": 200, "data": data})
    except Exception as e:
        return jsonify({"code": 503,
                        "error": "中继配对信息生成失败（%s）——请检查电脑端 "
                                 "master_secret（XIAOJU3_TUNNEL_SECRET 指向的 "
                                 "secret.key）与云中继服务器是否同源" % e}), 503


# ==================== 在家直连中继（批204：电脑自己当连接站，用户零操作） ====================
_LAN_RELAY_PORT = {"port": 18443}   # start 记录、status 回读（单进程内）


def _relay_pairing_payload(url, device_type="PC"):
    """按 /api/relay/pairing 同一口径签发配对载荷（指到给定 url）。
    家中继（/api/lan_relay/start）与云中继（/api/relay_cloud/pairing）
    共用同一签发实现——防三处口径漂移。master_secret 绝不进返回体。"""
    import hashlib as _hl
    import secrets as _secrets
    import tunnel_client as _tc
    env = _tc._load_env()
    secret = _tc.read_master_secret_file(_tc.resolve_master_secret_path(env))
    device_id = "PHONE-" + _secrets.token_hex(2).upper()
    token = _tc.derive_register_token(secret, device_id)
    ttl_days = int(env.get("XIAOJU3_TUNNEL_TTL_DAYS") or 7)
    ttl_exp = int(time.time()) + ttl_days * 86400
    ttl_token = _hl.sha256(secret + device_id.encode("utf-8")
                           + str(ttl_exp).encode("ascii")).hexdigest()
    try:
        from agent_state import identity_manager as _idm
        _identity_id = _idm.CREATOR_ID
        _identity_exp = int(ttl_exp)
        _identity_sig = m4_derive_identity_sig(secret, device_id,
                                               _identity_id, _identity_exp)
    except Exception:
        _identity_id, _identity_exp, _identity_sig = "", 0, ""
    return {"v": RELAY_PAIRING_PAYLOAD_VERSION,
            "type": RELAY_PAIRING_PAYLOAD_TYPE,
            "url": url, "account": env.get("XIAOJU3_TUNNEL_ACCOUNT") or "xiaoju",
            "device_id": device_id, "token": token,
            "device_type": device_type,
            "ttl_token": ttl_token, "ttl_exp": ttl_exp,
            "identity_id": _identity_id,
            "identity_sig": _identity_sig,
            "identity_exp": _identity_exp}
# 机箱原则：中继=进程内线程（lan_relay.py，aiohttp 已是锁定依赖零新依赖），
# 不要求用户跑脚本、不依赖仓库路径（_dev/relay/server.py 是开发件不进包）。
# 一键流程：起本机中继(0.0.0.0:18443, 自签证书首启生成后复用=指纹稳定) →
# 隧道重指向本机（全量 env 快照仅覆盖三键；停止按 .env 原样恢复）→
# 签发在家配对载荷（与 /api/relay/pairing 同一口径，仅 url=本机地址）。

def _lan_relay_paths():
    import lan_relay as _lr_unused   # noqa: F401  确认模块可导入
    import paths as _paths
    d = os.path.join(_paths.DATA_ROOT, "xiaoju3_data", "relay_local")
    return os.path.join(d, "relay.crt"), os.path.join(d, "relay.key")


def _lan_relay_cert_fingerprint(certfile):
    """本机中继证书 SHA-256 指纹（colon-hex 大写）；算不出返回空串（手机端宽容）。"""
    try:
        import base64 as _b64
        import hashlib as _hl
        import re as _re
        with open(certfile, encoding="utf-8", errors="replace") as fh:
            pem = fh.read()
        body = _re.sub(r"-----[^-]+-----", "", pem).replace("\r", "").replace("\n", "")
        der = _b64.b64decode(body)
        digest = _hl.sha256(der).hexdigest().upper()
        return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))
    except Exception:
        return ""


def _lan_relay_token_validator(secret):
    """register 帧 token 校验回调（长期 token + S1-1 短期凭证两档，
    口径同 /api/relay/pairing 的派生与 _dev/relay/auth.py）。"""
    import hashlib as _hl
    import hmac as _hmac

    def _v(frame):
        device_id = str(frame.get("device_id") or "")
        token = str(frame.get("token") or "")
        try:
            import tunnel_client as _tc
            want = _tc.derive_register_token(secret, device_id)
        except Exception as e:
            return False, "token 派生失败（%s）" % e
        if _hmac.compare_digest(str(want), token):
            return True, ""
        ttl_token = str(frame.get("ttl_token") or "")
        ttl_exp = str(frame.get("ttl_exp") or "")
        if ttl_token and ttl_exp:
            want_ttl = _hl.sha256(secret + device_id.encode("utf-8")
                                  + ttl_exp.encode("ascii")).hexdigest()
            if _hmac.compare_digest(want_ttl, ttl_token):
                try:
                    if int(ttl_exp) > int(time.time()):
                        return True, ""
                    return False, "短期凭证已过期"
                except ValueError:
                    return False, "ttl_exp 非法"
        return False, "token 校验失败"
    return _v


@app.route('/api/lan_relay/start', methods=['POST'])
@_relay_forbidden
def api_lan_relay_start():
    """一键起本机中继 + 隧道重指向本机 + 签发在家配对载荷。绝不 500（pairing 同款全包 try）。"""
    import secrets as _secrets
    try:
        import lan_relay as _lr
        import tunnel_client as _tc
        env = _tc._load_env()
        secret = _tc.read_master_secret_file(_tc.resolve_master_secret_path(env))
    except Exception as e:
        return jsonify({"code": 503,
                        "error": "在家直连启动失败：master_secret 读取失败（%s）"
                                 "——需要与配对签发同源" % e}), 503
    # 端口：默认 18443；body 可带 {"port": N} 覆盖（测试/将来弹性用）。
    # 被占时给人话报错（503），绝不静默换端口——端口是配对载荷与防火墙
    # 规则的一部分，换了手机端/防火墙就对不上。
    try:
        body = request.get_json(silent=True) or {}
        port = int(body.get("port") or 18443)
    except (TypeError, ValueError):
        port = 18443
    if not (1024 <= port <= 65535):
        return jsonify({"code": 400, "error": "端口非法（1024-65535）"}), 400
    _LAN_RELAY_PORT["port"] = port
    certfile, keyfile = _lan_relay_paths()
    ok, reason = _lr.start_lan_relay(port, certfile, keyfile,
                                     _lan_relay_token_validator(secret))
    if not ok:
        return jsonify({"code": 503, "error": "在家直连启动失败：%s" % reason}), 503
    lan_ip = _lr.lan_relay_primary_ip()
    # 隧道重指向本机：全量 env 快照仅覆盖三键（保守其余键原样），失败不阻塞
    # 中继本体（手机仍可直连本机中继，PC 桥接稍后恢复）
    tunnel_redirected = False
    try:
        redirect_env = _tc._load_env()
        redirect_env["XIAOJU3_TUNNEL_ENABLED"] = "1"
        redirect_env["XIAOJU3_TUNNEL_URL"] = "wss://127.0.0.1:%d" % port
        redirect_env["XIAOJU3_TUNNEL_CAFILE"] = certfile
        _tc.stop_background(timeout=5.0)
        tunnel_redirected = bool(_tc.start_background(env=redirect_env))
    except Exception as e:
        print("[lan-relay] 隧道重指向失败（中继仍在跑，手机仍可直连）: %r" % e)
    # —— 配对载荷：与 /api/relay/pairing 同一签发口径（共用 _relay_pairing_payload
    #    助手，仅 url=本机地址）；fp=本机证书指纹 ——
    url = "wss://%s:%d" % (lan_ip, port)
    payload = _relay_pairing_payload(url)
    payload["fp"] = _lan_relay_cert_fingerprint(certfile)
    return jsonify({"code": 200, "data": dict(payload,
                    lan_ip=lan_ip, port=port,
                    tunnel_redirected=tunnel_redirected)})


@app.route('/api/lan_relay/stop', methods=['POST'])
@_relay_forbidden
def api_lan_relay_stop():
    """停本机中继 + 隧道按 .env 原样恢复。绝不 500。"""
    try:
        import lan_relay as _lr
        import tunnel_client as _tc
        _lr.stop_lan_relay()
        restored = False
        try:
            _tc.stop_background(timeout=5.0)
            restored = bool(_tc.start_background())   # 默认 env=os.environ+.env 原样
        except Exception as e:
            print("[lan-relay] 隧道恢复失败: %r" % e)
        return jsonify({"code": 200, "data": {"running": False,
                        "tunnel_restored": restored}})
    except Exception as e:
        return jsonify({"code": 503, "error": "停止失败：%s" % e}), 503


@app.route('/api/lan_relay/status')
@_relay_forbidden
def api_lan_relay_status():
    """只读状态（控制台卡轮询/重开弹窗回填用）。绝不返回密钥。"""
    try:
        import lan_relay as _lr
        running = _lr.lan_relay_running()
        data = {"running": running, "lan_ip": _lr.lan_relay_primary_ip(),
                "port": _LAN_RELAY_PORT["port"],
                "online": _lr.lan_relay_online("xiaoju")}
        certfile, _kf = _lan_relay_paths()
        data["fp"] = _lan_relay_cert_fingerprint(certfile) if running else ""
        return jsonify({"code": 200, "data": data})
    except Exception as e:
        return jsonify({"code": 503, "error": "状态读取失败：%s" % e}), 503


    except Exception as e:
        return jsonify({"code": 503, "error": "状态读取失败：%s" % e}), 503


# ==================== 意识包一键导出（批207：一个意识两具身体 · 电脑端） ====================
# 复用 soul_pack.export_consciousness（不另写加密）；后台线程导出不卡界面；
# 口令只在 start 请求体里出现一次、传给后台线程后即从 job 字典外的一切
# 结构中消失——绝不进日志、进度、返回体、落盘文件。
_SOUL_EXPORT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "xiaoju3_data", "soul_exports")
_SOUL_EXPORT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "xiaoju3_data", "soul_exports")
_SOUL_EXPORT_JOBS = {}
_SOUL_EXPORT_LOCK = threading.Lock()


def _soul_export_worker(job, out_path, passphrase):
    import time as _t
    t0 = _t.time()
    try:
        import soul_pack as _sp

        def on_progress(done, total_bytes):
            with _SOUL_EXPORT_LOCK:
                job["done_files"] = int(done)
                job["total_bytes"] = int(total_bytes)

        summary = _sp.export_consciousness(
            out_path, passphrase, on_progress=on_progress)
        with _SOUL_EXPORT_LOCK:
            job.update({"state": "done", "ok": True,
                        "files": summary.get("files", 0),
                        "bytes": summary.get("bytes", 0),
                        "pack_size": summary.get("pack_size", 0),
                        "memory_files": summary.get("memory_files", 0),
                        "env_keys": summary.get("env_keys", 0),
                        "elapsed": round(_t.time() - t0, 1),
                        "path": out_path})
    except _sp.SoulPackError as e:
        with _SOUL_EXPORT_LOCK:
            job.update({"state": "failed", "ok": False,
                        "error": str(e), "elapsed": round(_t.time() - t0, 1)})
    except Exception as e:
        with _SOUL_EXPORT_LOCK:
            job.update({"state": "failed", "ok": False,
                        "error": "导出失败：%r" % e, "elapsed": round(_t.time() - t0, 1)})


def _soul_exports_dir():
    """导出目录（模块常量 _SOUL_EXPORT_DIR——测试可覆写到临时目录）。"""
    os.makedirs(_SOUL_EXPORT_DIR, exist_ok=True)
    return _SOUL_EXPORT_DIR


@app.route('/api/soul_export/start', methods=['POST'])
@_relay_forbidden
def api_soul_export_start():
    """发起意识包导出（后台线程）。口令校验两次一致；不落盘不进日志。"""
    body = request.get_json(silent=True) or {}
    pw1 = str(body.get("passphrase") or "")
    pw2 = str(body.get("passphrase2") or "")
    if len(pw1) < 6:
        return jsonify({"code": 400,
                        "error": "口令至少 6 位——这个口令丢了就打不开包"}), 400
    if pw1 != pw2:
        return jsonify({"code": 400, "error": "两次输入的口令不一致"}), 400
    import uuid as _uuid
    job_id = _uuid.uuid4().hex[:12]
    stamp = _datetime_now_stamp()
    out_path = os.path.join(_soul_exports_dir(),
                            "soul_%s.xj3soul" % stamp)
    job = {"job_id": job_id, "state": "running", "ok": None,
           "done_files": 0, "total_bytes": 0, "files": 0, "bytes": 0,
           "pack_size": 0, "memory_files": 0, "env_keys": 0,
           "elapsed": 0, "path": out_path, "error": ""}
    with _SOUL_EXPORT_LOCK:
        _SOUL_EXPORT_JOBS[job_id] = job
    import soul_pack as _sp
    t = threading.Thread(
        target=_soul_export_worker,
        args=(job, out_path, pw1), daemon=True,
        name="xj3-soul-export-" + job_id)
    t.start()
    return jsonify({"code": 200, "data": {"job_id": job_id,
                    "dir": _soul_exports_dir()}})


def _datetime_now_stamp():
    import time as _t
    return _t.strftime("%Y%m%d-%H%M%S")


@app.route('/api/soul_export/status')
@_relay_forbidden
def api_soul_export_status():
    job_id = str(request.args.get("job_id") or "")
    with _SOUL_EXPORT_LOCK:
        job = _SOUL_EXPORT_JOBS.get(job_id)
        if job is None:
            return jsonify({"code": 404, "error": "任务不存在"}), 404
        snap = {k: job.get(k) for k in
                ("state", "ok", "done_files", "total_bytes", "files",
                 "bytes", "pack_size", "memory_files", "env_keys",
                 "elapsed", "path", "error", "job_id")}
        snap["done"] = (job.get("state") == "done")
    return jsonify({"code": 200, "data": snap})


@app.route('/api/soul_export/open_folder', methods=['POST'])
@_relay_forbidden
def api_soul_export_open_folder():
    """在资源管理器里打开导出目录（本机控制台专属；中继来源一律拒）。"""
    d = _soul_exports_dir()
    os.makedirs(d, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(d)   # noqa: S606 —— 仅本机回环控制台触发
            return jsonify({"code": 200, "data": {"opened": d}})
        return jsonify({"code": 503, "error": "非 Windows 环境不支持自动打开"}), 503
    except Exception as e:
        return jsonify({"code": 503, "error": "打开失败：%s" % e}), 503


# ==================== B 机浏览器接入（批206f②：Console 角色） ====================
# B 机浏览器（另一台电脑）打开 A 机 5003 → 未配对显示配对门 → 输 6 位码
# → 换 CONSOLE 凭证四件 → 之后带 X-XJ3-Identity-* 四头走 LAN 验签。
# 身份层：identity_id=CONSOLE-xxyy（绝不等于 CREATOR_ID，绝不拿 creator 权限）。
# 踢设备：/api/console/revoke 把 device_id 加进 _CONSOLE_REVOKED，身份注入
# 时直接视同验签失败（下一个请求即 403）。
_CONSOLE_PAIR_CODES = {}        # code -> {exp, identity_id, sig, identity_exp, device_id}
_CONSOLE_REVOKED = set()


def _console_pairing_code():
    import secrets as _secrets
    code = "".join(_secrets.choice("0123456789") for _ in range(6))
    device_id = "CONSOLE-" + _secrets.token_hex(2).upper()
    identity_id = device_id
    exp = int(time.time()) + 300
    sig = m4_derive_identity_sig(_m4_secret(), device_id, identity_id, exp)
    _CONSOLE_PAIR_CODES[code] = {
        "exp": exp, "device_id": device_id,
        "identity_id": identity_id, "sig": sig}
    return code, _CONSOLE_PAIR_CODES[code]


@app.route('/api/console/pairing_code', methods=['POST'])
@_relay_forbidden
def api_console_pairing_code():
    """回环控制台签发 B 机配对码（TTL 300s，一次性）。"""
    code, info = _console_pairing_code()
    return jsonify({"code": 200, "data": {"code": code,
                    "device_id": info["device_id"], "exp": info["exp"]}})


@app.route('/api/console/pair', methods=['POST'])
def api_console_pair():
    """B 机输码换 CONSOLE 凭证（豁免鉴权：本端点自身靠 6 位码一次性+TTL 保护）。"""
    body = request.get_json(silent=True) or {}
    code = str(body.get("code") or "").strip()
    info = _CONSOLE_PAIR_CODES.pop(code, None)
    if info is None or info.get("exp", 0) < int(time.time()):
        return jsonify({"code": 403,
                        "error": "配对码无效或已过期——请在电脑端控制台重新生成"}), 403
    return jsonify({"code": 200, "data": {
        "device_id": info["device_id"],
        "identity_id": info["identity_id"],
        "identity_sig": info["sig"],
        "identity_exp": info["exp"],
        "role": "Console"}})


@app.route('/api/console/revoke', methods=['POST'])
@_relay_forbidden
def api_console_revoke():
    """踢掉 Console 设备（回环控制台专属）。"""
    body = request.get_json(silent=True) or {}
    device_id = str(body.get("device_id") or "").strip()
    if not device_id.startswith("CONSOLE-"):
        return jsonify({"code": 400, "error": "device_id 必须是 CONSOLE- 前缀"}), 400
    _CONSOLE_REVOKED.add(device_id)
    return jsonify({"code": 200, "data": {"revoked": device_id}})


# ==================== 云中继一键部署（批204：用户自己的 Ubuntu 服务器） ====================
# 编排在 relay_deploy.py（SSH 执行器可注入，单测不真连）；这里只管任务
# 生命周期与进度查询。密码只进 SSH 连接参数（内存），绝不进日志/进度/返回体。
_DEPLOY_JOBS = {}
_DEPLOY_JOBS_LOCK = threading.Lock()


def _deploy_job_worker(job, host, username, password, key_path,
                       server_port, ssh_port):
    import relay_deploy as _rd

    def on_step(i, state_, detail):
        with _DEPLOY_JOBS_LOCK:
            job["steps"][i]["state"] = state_
            job["steps"][i]["detail"] = str(detail)[:200]

    try:
        result = _rd.deploy_relay(host, username, server_port=server_port,
                                  ssh_port=ssh_port, password=password,
                                  key_path=key_path, on_step=on_step)
        with _DEPLOY_JOBS_LOCK:
            job["ok"] = True
            job["address"] = result["address"]
            job["done"] = True
    except _rd.DeployError as e:
        with _DEPLOY_JOBS_LOCK:
            job["ok"] = False
            job["error"] = "卡在「%s」：%s" % (e.step_name, str(e))
            job["failed_step"] = e.step_index
            job["done"] = True
            if 0 <= e.step_index < len(job["steps"]):
                job["steps"][e.step_index]["state"] = "fail"
    except Exception as e:
        with _DEPLOY_JOBS_LOCK:
            job["ok"] = False
            job["error"] = "部署异常：%r" % e
            job["done"] = True


@app.route('/api/relay_cloud/deploy', methods=['POST'])
@_relay_forbidden
def api_relay_cloud_deploy():
    """发起云中继一键部署（后台线程跑，前端轮询 status）。绝不 500 无人话。"""
    body = request.get_json(silent=True) or {}
    host = str(body.get("host") or "").strip()
    username = str(body.get("username") or "ubuntu").strip() or "ubuntu"
    password = str(body.get("password") or "")
    key_path = str(body.get("key_path") or "").strip()
    try:
        server_port = int(body.get("server_port") or 8443)
        ssh_port = int(body.get("ssh_port") or 22)
    except (TypeError, ValueError):
        return jsonify({"code": 400, "error": "端口必须是数字"}), 400
    if not host:
        return jsonify({"code": 400, "error": "缺服务器地址"}), 400
    if not (password or key_path):
        return jsonify({"code": 400,
                        "error": "缺登录方式：填密码或密钥文件路径（二选一）"}), 400
    if not (1 <= server_port <= 65535 and 1 <= ssh_port <= 65535):
        return jsonify({"code": 400, "error": "端口范围非法"}), 400
    import uuid as _uuid
    job_id = _uuid.uuid4().hex[:12]
    import relay_deploy as _rd
    job = {"job_id": job_id,
           "steps": [{"name": n, "state": "wait", "detail": ""}
                     for n in _rd.STEP_NAMES],
           "done": False, "ok": None, "error": "", "address": "",
           "host": host, "server_port": server_port}
    t = threading.Thread(target=_deploy_job_worker,
                         args=(job, host, username, password, key_path,
                               server_port, ssh_port),
                         daemon=True, name="xj3-relay-deploy-" + job_id)
    with _DEPLOY_JOBS_LOCK:
        _DEPLOY_JOBS[job_id] = job
    t.start()
    return jsonify({"code": 200, "data": {"job_id": job_id}})


@app.route('/api/relay_cloud/deploy/status')
@_relay_forbidden
def api_relay_cloud_deploy_status():
    """进度查询（返回体绝不含密码/密钥路径——本来就只存步骤与人话）。"""
    job_id = str(request.args.get("job_id") or "")
    with _DEPLOY_JOBS_LOCK:
        job = _DEPLOY_JOBS.get(job_id)
        if job is None:
            return jsonify({"code": 404, "error": "任务不存在（可能已重启丢失）"}), 404
        snapshot = {
            "job_id": job_id, "steps": [dict(s) for s in job["steps"]],
            "done": job["done"], "ok": job["ok"], "error": job["error"],
            "address": job["address"], "host": job["host"],
            "server_port": job["server_port"],
        }
    return jsonify({"code": 200, "data": snapshot})


@app.route('/api/relay_cloud/pairing', methods=['POST'])
@_relay_forbidden
def api_relay_cloud_pairing():
    """给用户自己部署的云中继签发配对载荷（「生成配对码」按钮用）。
    fp 留空（远端证书指纹未回取，手机端对空 fp 宽容——TOFU 照常弹窗）。"""
    body = request.get_json(silent=True) or {}
    host = str(body.get("host") or "").strip()
    try:
        server_port = int(body.get("server_port") or 8443)
    except (TypeError, ValueError):
        server_port = 8443
    if not host:
        return jsonify({"code": 400, "error": "缺服务器地址"}), 400
    if not (1 <= server_port <= 65535):
        return jsonify({"code": 400, "error": "端口范围非法"}), 400
    try:
        payload = _relay_pairing_payload("wss://%s:%d" % (host, server_port))
        payload["fp"] = ""
        return jsonify({"code": 200, "data": payload})
    except Exception as e:
        return jsonify({"code": 503,
                        "error": "配对码生成失败（%s）——需要电脑端 "
                                 "master_secret 与签发同源" % e}), 503


# ============================ 桌面技能（DA1 录制回放） ============================
# 2026-10-31 队长拍板立项：🧰 工具面板「技能录制」入口的后端。desktop_tools
# lazy import（仪表盘启动零负担）；敏感窗口硬拦截在 desktop_tools 内 fail-closed。
# 面板直属主人（儿童锁口径：网页控制台视为成人设备），模型工具 desktop_* 另受
# LV4 门禁（tool_registry level:4）。

def _desktop():
    from importlib import import_module
    return import_module("desktop_tools")


@app.route('/api/desktop/record/start', methods=['POST'])
@_relay_forbidden
def api_desktop_record_start():
    """开始录制桌面操作（body: {name, trigger}）。"""
    payload = request.get_json(silent=True) or {}
    try:
        ok, data = _desktop().api_record_start(
            payload.get("name"), payload.get("trigger", ""))
        return jsonify({"code": 200 if ok else 400, "data": data})
    except Exception as e:
        return jsonify({"code": 500, "data": {"message": "录制启动失败: %s" % e}})


@app.route('/api/desktop/record/stop', methods=['POST'])
@_relay_forbidden
def api_desktop_record_stop():
    """停止录制并保存技能。"""
    try:
        ok, data = _desktop().api_record_stop()
        return jsonify({"code": 200 if ok else 400, "data": data})
    except Exception as e:
        return jsonify({"code": 500, "data": {"message": "停止失败: %s" % e}})


@app.route('/api/desktop/record/status')
@_relay_forbidden
def api_desktop_record_status():
    """录制状态轮询（录制中 1.5s 一次）。"""
    try:
        return jsonify({"code": 200, "data": _desktop().api_record_status()})
    except Exception as e:
        return jsonify({"code": 500, "data": {"recording": False,
                                              "message": str(e)}})


@app.route('/api/desktop/skills')
@_relay_forbidden
def api_desktop_skills():
    """技能库清单。"""
    try:
        ok, skills = _desktop().api_skills_list()
        return jsonify({"code": 200 if ok else 500, "data": {"skills": skills}})
    except Exception as e:
        return jsonify({"code": 500, "data": {"skills": [],
                                              "message": str(e)}})


@app.route('/api/desktop/skills/run', methods=['POST'])
@_relay_forbidden
def api_desktop_skill_run():
    """回放技能（真实执行鼠标键盘；敏感窗口在 desktop_tools 内硬拦截）。"""
    payload = request.get_json(silent=True) or {}
    try:
        ok, data = _desktop().api_skill_run(payload.get("name"))
        return jsonify({"code": 200 if ok else 400, "data": data})
    except Exception as e:
        return jsonify({"code": 500, "data": {"message": "回放失败: %s" % e}})


@app.after_request
def _apk_cors_headers(resp):
    """APK 遥控壳跨域放行（2026-10-29）：Capacitor WebView 源
    （http://localhost）访问局域网后端属跨域——有 Origin 头才补 CORS
    （桌面同源请求零变化；内网工具无公网暴露，* 放行可接受）。Flask 的
    自动 OPTIONS 应答经本钩子同样带上 CORS 头=预检通过。"""
    try:
        if request.headers.get("Origin"):
            resp.headers["Access-Control-Allow-Origin"] = "*"
            resp.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Authorization, X-API-Key"
                # [批48 / M4] 手机身份凭证四头 + 隧道桥接两头 + LAN 码
                ", X-Auth, XIAOJU3_CREATOR_ID, X-XJ3-Via"
                ", X-XJ3-Identity-Id, X-XJ3-Identity-Sig"
                ", X-XJ3-Identity-Exp, X-XJ3-Identity-Device"
                ", X-XJ3-Relay-Identity, X-XJ3-Relay-Identity-Sig")
            resp.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, DELETE, OPTIONS")
    except Exception:
        pass   # CORS 头补写失败不影响主响应
    return resp


# 🛡️ 迁移守望探测端点（架构 §8，migration docstring 接入示例：一行注册；
# 原 :5002 main.py 注册点随架构合并迁入）
app.register_blueprint(health_bp)

# ⚙️ #264 配置面板 settings API（B1：分档权限门/掩码密钥页/审计——
# register_settings_routes 内部全静默降级，缺 settings_tiers.json 时
# items 空且写入全拒，不碰主链）
from settings_api import register_settings_routes as _register_settings  # noqa: E402
_register_settings(app)

# 资源根（保名重定义，方案 §1.2）：新版控制台前端文件与 assets 的静态托管基准——
# frozen 下为 _MEIPASS（datas 只读），非 frozen 与项目根同值，行为不变
PROJECT_ROOT = paths.RESOURCE_ROOT


@app.after_request
def _no_store_static(resp):
    """静态路由统一 no-store：刷新页面即取最新 JS，行为跨 Werkzeug 版本/代理确定。

    send_from_directory 的默认缓存头随版本/反代而变（可能回落启发式缓存），
    这里对 /console*（控制台页与前端脚本）与 /assets*（吉祥物素材）显式覆盖；
    /api/* 接口响应不套用。
    """
    if request.path.startswith("/console") or request.path.startswith("/assets/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp

# 仪表盘进程启动时间（psutil.boot_time 不可用时"运行时长"兜底基准）
PROCESS_START = int(time.time())


# ============================ 访问日志刷屏抑制 ============================
# 用户口径：/api/status（前端 2s 轮询）、/api/balance（余额 60s 轮询）与
# /api/history（终端记录标签页轮询，GET 带 ?source= 等任意参数）的 werkzeug
# 访问日志高频刷屏，予以屏蔽；/api/chat、/onebot、/api/tts、/console 等
# 其余照常输出。
# 实现取舍（对任务建议"降为 DEBUG"的修正）：werkzeug 3.x 首次打日志时会
# 给 logger 自挂 NOTSET 级 StreamHandler（见 werkzeug/_internal._log），
# 而 logger 级别只在 emit 入口把关、不约束 handler——被降级的 DEBUG 记录
# 仍会经 handler 输出。故本过滤器对轮询路径的记录直接返回 False（拦截，
# 等效"任何日志级别下不可见"）；setLevel(INFO) 保底：确保非拦截访问日志
# 在无宿主日志配置时仍按 INFO 正常输出。
_QUIET_LOG_PREFIXES = ("/api/status", "/api/balance", "/api/history")


class _PollAccessFilter(logging.Filter):
    """高频轮询路径（/api/status、/api/balance、/api/history）的 werkzeug
    访问日志拦截器。"""

    # 访问日志行形如：'127.0.0.1 - - [01/Oct/2026 12:00:00] "GET /api/status HTTP/1.1" 200 -'
    _REQUEST_LINE_RE = re.compile(r'"[A-Z]+ (\S+)(?: HTTP/[^"]*)?"')

    def filter(self, record):
        match = self._REQUEST_LINE_RE.search(record.getMessage())
        if match:
            path = match.group(1).split("?", 1)[0]   # 剥查询串只比对路径
            if path.startswith(_QUIET_LOG_PREFIXES):
                return False   # 拦截（取舍说明见上方注释）
        return True


_werkzeug_logger = logging.getLogger("werkzeug")
_werkzeug_logger.setLevel(logging.INFO)   # 保底（取舍说明见上方注释）
_werkzeug_logger.addFilter(_PollAccessFilter())

# ==================== /onebot 心跳事件访问日志抑制（原 :5002 main.py 迁入） ====================
# 用户口径：LLOneBot 心跳（meta_event 的 heartbeat/lifecycle 等高频事件）每次
# POST /onebot 都打一条 werkzeug 访问日志，长期运行刷屏。心跳与消息事件同为
# POST /onebot，访问日志行无法区分——视图内对 meta_event 事件打一次性线程
# 标记，过滤器据此只拦截心跳那一次请求的访问日志；消息类 /onebot 日志保留。
# 拦截（filter 返回 False）而非"降为 DEBUG"的取舍见 _PollAccessFilter 上方
# 注释：werkzeug 3.x 自挂 NOTSET 级 handler，降级 DEBUG 仍会被输出；直接拦截
# 跨日志配置行为确定。
_onebot_meta_local = threading.local()   # 当前线程是否正处理 meta_event 心跳类事件


class _HeartbeatAccessFilter(logging.Filter):
    """meta_event 心跳请求的 werkzeug 访问日志拦截器（一次性线程标记）。"""

    def filter(self, record):
        if getattr(_onebot_meta_local, "is_meta_event", False):
            _onebot_meta_local.is_meta_event = False   # 标记一次性：仅覆盖本次请求
            return False
        return True


_werkzeug_logger.addFilter(_HeartbeatAccessFilter())


# ============================ 静态托管 ============================

@app.route('/assets/<path:filename>')
def get_assets(filename):
    """桌宠吉祥物等静态资源（assets/ 目录，缺失时 404 为文档已知问题）。"""
    return send_from_directory(os.path.join(PROJECT_ROOT, 'assets'), filename)


@app.route('/console')
def console():
    """新版控制台首页（index.html + console.js + desktop-pet.js）。

    防缓存终极方案（2026-10-01 用户指令）：返回前给 index.html 中引用的
    前端脚本自动追加时间戳版本参数（console.js?v=<文件mtime>）——文件每次
    更新版本号随之变化，浏览器必然拉取最新 JS，无需手动改版本号；
    叠加 after_request 的 no-store 头双保险。
    """
    html_path = os.path.join(PROJECT_ROOT, 'index.html')
    try:
        with open(html_path, 'r', encoding='utf-8') as f:
            html = f.read()
    except OSError:
        return send_from_directory(PROJECT_ROOT, 'index.html')

    # [R2-1] 本机会话令牌注入：只有回环（老板本机控制台）才注入，LAN 访客
    # 拿不到；console.js 的全局 fetch 包装会自动带上 X-XJ3-Local-Token。
    try:
        if request.remote_addr in ("127.0.0.1", "::1"):
            _tok = _local_token()
            if _tok:
                import json as _json
                _inj = ('<script>window.__XJ3_LOCAL_TOKEN=%s;</script>'
                        % _json.dumps(_tok))
                if "</head>" in html:
                    html = html.replace("</head>", _inj + "</head>", 1)
                else:
                    html = _inj + html
    except Exception:
        pass   # 注入失败不挡页面：控制台可用性优先，令牌门按无令牌放行

    def _mtime_ver(name):
        try:
            return str(int(os.path.getmtime(os.path.join(PROJECT_ROOT, name))))
        except OSError:
            return '0'

    html = html.replace('src="/console/desktop-pet.js"',
                        f'src="/console/desktop-pet.js?v={_mtime_ver("desktop-pet.js")}"')
    # 桌宠动态引导（2026-10-28 默认关）：js 赋值形态的引用同样带版本参数
    html = html.replace("s.src = '/console/desktop-pet.js';",
                        f"s.src = '/console/desktop-pet.js?v={_mtime_ver('desktop-pet.js')}';")
    # 2026-10-31 修 fc3b68c 回归：index.html 裸引用被改为带 ?v= 的静态版本
    # （APK file:// 资产需要静态 ?v=，桌面经 Flask 托管需要 mtime 动态版本）
    # ——replace 子串失配导致桌面端版本注入失效（mtime 变了版本不变）。
    # 正则化：无论源是裸引用还是 ?v= 引用，一律重写为 mtime 动态版本。
    html = re.sub(r'src="/console/console\.js(?:\?v=[^"]*)?"',
                  'src="/console/console.js?v=' + _mtime_ver("console.js") + '"',
                  html)
    html = re.sub(r'src="/console/xj3_network_core\.js(?:\?v=[^"]*)?"',
                  'src="/console/xj3_network_core.js?v=' + _mtime_ver("xj3_network_core.js") + '"',
                  html)
    # 🧪 #222 测试版显性标识（2026-11-05）：标题带 [测试版] + 顶部暗红横幅
    # （一眼可辨，防止启动错版本）。正式版零改动。
    if paths.is_test_build():
        html = html.replace(
            "<title>", "<title>[测试版] ", 1)
        html = html.replace(
            "<body>",
            '<body><div style="background:#7f1d1d;color:#fff;text-align:center;'
            'padding:6px 0;font-size:13px;font-weight:600;'
            'position:sticky;top:0;z-index:99999;">'
            "⚠️ 测试版运行中 —— 数据目录 xiaoju3_data_test（与正式版隔离）"
            "</div>", 1)
    return html


@app.route('/console/<path:filename>')
def console_static(filename):
    return send_from_directory(PROJECT_ROOT, filename)


# ============================ 工具函数 ============================

# 温度读取失败/平台不支持时 /api/status 的占位文案（用户口径，替换旧恒 0.0）
NO_TEMP_TEXT = "暂无温度"


# 批73 性能：pynvml 会话级复用状态（进程内 init 一次 + 失败熔断开关）
# —— _temp_from_nvml 每请求 init/shutdown 在 2s 轮询下实测 588ms/200 次
# 纯驱动开关销开销；_NVML_INITED 线程安全性由 GIL 保证的布尔翻转兜底
# （最坏并发双 init，NVML 幂等无害），_NVML_FAILED 熔断 init 失败机器。
_NVML_INITED = False
_NVML_FAILED = False
_NVML_FAILED_AT = None   # 批75：熔断时间戳（monotonic），TTL 300s 后自动重试
_CPU_WARMED = False      # 批75：cpu_percent 非阻塞首调 0.0 兜底标记


def _nvml_ready(mark_inited=False):
    """NVML 会话级 init 状态读写（批73 优化②辅助纯函数）。"""
    global _NVML_INITED
    if mark_inited:
        _NVML_INITED = True
    return _NVML_INITED


def _temp_from_nvml():
    """温度优先级⓪（Windows 有 N 卡时）：pynvml 读 GPU 温度（NVML 驱动
    接口用户态可读、无需管理员——2026-10-16 用户拍板一期，实测 47°C 与
    NVIDIA App 同源）。注意读的是 **GPU 温度**非 CPU。驱动缺席/未装
    pynvml/任何异常返回 None 落回原三级链（Linux/香橙派不受影响，
    核显机器亦不受影响）。

    ⚡ 批73 性能（cProfile 实测）：2s 轮询下每请求 nvmlInit+Shutdown
    = 2.2ms + 0.7ms（200 次 /api/status 里 588ms 纯驱动开关销）——
    改进程内 init 一次复用（_NVML_FAILED 熔断：init 失败机器本轮
    进程永不再试，保持"任何异常落回下一级链"口径，行为零变化）。
    锚：tests/test_system_temp.py（异常吞/复用不再重复 init/
    失败熔断三态）+ tests/test_dashboard.py（mock 链不受影响）。

    🔧 批75（秘书 P3 审计）：熔断加 300s TTL——进程级永久熔断会让
    驱动短暂异常（如 NVIDIA 服务重启窗口）导致整场会话无 GPU 温度
    且 UI 无提示；300s 后自动重试一次 init，重试开销可忽略（每 5 分钟
    一次 vs 修复前每请求一次）。"""
    global _NVML_FAILED, _NVML_FAILED_AT
    if _NVML_FAILED:
        now = time.monotonic()
        if _NVML_FAILED_AT is None or (now - _NVML_FAILED_AT) < 300:
            return None
        # TTL 到期：解除熔断重试一次（重试再失败会重新盖上新时间戳）
        _NVML_FAILED = False
        _NVML_FAILED_AT = None
    try:
        import pynvml
        if not _nvml_ready():
            pynvml.nvmlInit()
            _nvml_ready(True)
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            value = pynvml.nvmlDeviceGetTemperature(
                handle, pynvml.NVML_TEMPERATURE_GPU)
            if value:
                return float(value)
        finally:
            pass   # 批73：会话级复用，不再每请求 nvmlShutdown
    except Exception:
        # init/驱动异常：熔断 300s（批75：TTL 化——短暂异常自愈，
        # 持久异常（无 N 卡/未装驱动）每 300s 只白付一次重试开销）
        _NVML_FAILED = True
        _NVML_FAILED_AT = time.monotonic()
    return None


def _temp_from_psutil():
    """温度优先级①：psutil.sensors_temperatures 跨平台首选（Linux/香橙派
    直接可用；Windows 上 psutil 未实现该方法，抛 NotImplementedError 后
    自然落到下一优先级）。无可用值返回 None。"""
    try:
        temps = psutil.sensors_temperatures()
        for entries in (temps or {}).values():
            for t in entries:
                if getattr(t, "current", None):
                    return float(t.current)
    except Exception:
        pass
    return None


def _temp_from_wmi():
    """温度优先级②（Windows）：WMI MSAcpi_ThermalZoneTemperature 的
    CurrentTemperature 为开尔文×10，转换摄氏度 = (值 / 10) - 273.15。
    wmi 为 Windows 专用依赖（requirements.txt）：函数内延迟导入，未安装 /
    非 Windows / 无传感器或权限不足（多数设备该命名空间需管理员）时返回
    None 优雅跳过，绝不让 import 崩溃。"""
    try:
        import wmi  # 延迟导入：未装 / 非 Windows 优雅跳过
    except Exception:
        return None
    try:
        zones = wmi.WMI(namespace="root/wmi").MSAcpi_ThermalZoneTemperature()
        for zone in zones:
            current = getattr(zone, "CurrentTemperature", None)
            if current:
                return float(current) / 10.0 - 273.15
    except Exception:
        pass
    return None


def _temp_from_sys_thermal():
    """温度优先级③（Linux/香橙派）：/sys/class/thermal/thermal_zone*/temp
    单位为毫摄氏度，÷1000 转摄氏度；按路径序取第一个可解析的有效值，
    读不到/非数字（驱动未就绪）跳过继续。无可用 zone 返回 None。"""
    for path in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read().strip()
            if raw:
                return float(raw) / 1000.0   # 毫摄氏度 → 摄氏度
        except (OSError, ValueError):
            continue
    return None


def get_cpu_temp():
    """读取 CPU 温度（用户口径三平台优先级）：
    ⓪ pynvml GPU 温度（Windows 有 N 卡）→ ① psutil.sensors_temperatures →
    ② Windows wmi → ③ Linux /sys/class/thermal。
    读取失败或平台不支持返回字符串 "暂无温度"（替换旧恒 0.0）；成功返回
    float 摄氏度。"""
    for reader in (_temp_from_nvml, _temp_from_psutil, _temp_from_wmi,
                   _temp_from_sys_thermal):
        value = reader()
        if value is not None:
            return float(value)
    return NO_TEMP_TEXT


def _boot_ts():
    """系统启动时间戳（旧版页"运行时长"推算基准），失败回退进程启动时间。"""
    try:
        return int(psutil.boot_time())
    except Exception:
        return PROCESS_START


# ============================ 旧版蓝色单页 ============================

@app.route("/")
def index():
    """旧版仪表盘内嵌页（兼容保留）。已改读 /api/status 的嵌套字段，
    修复文档 §3 标注的 data.temp / data.uptime 字段失配问题。"""
    return render_template_string('''
    <!DOCTYPE html>
    <html lang="zh-CN">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>🍊 小橘3号控制台</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
            body { background: #f9fafb; color: #333; height: 100vh; display: flex; overflow: hidden; }
            .left-panel { width: 33.33%; background: #fff; border-right: 1px solid #e5e7eb; display: flex; flex-direction: column; padding: 20px; }
            .left-panel h2 { font-size: 16px; color: #6b7280; margin-bottom: 20px; border-bottom: 1px solid #f3f4f6; padding-bottom: 10px; }
            .status-item { margin-bottom: 20px; }
            .status-item label { display: flex; justify-content: space-between; font-size: 14px; margin-bottom: 8px; }
            .progress-bg { width: 100%; height: 8px; background: #e5e7eb; border-radius: 4px; overflow: hidden; }
            .progress-bar { height: 100%; background: #3b82f6; border-radius: 4px; width: 0%; transition: width 0.3s; }
            .progress-bar.temp { background: #ef4444; }
            .right-panel { flex: 1; display: flex; flex-direction: column; position: relative; }
            .chat-history { flex: 1; overflow-y: auto; padding: 20px; padding-bottom: 120px; }
            .message { margin-bottom: 20px; display: flex; }
            .message.user { justify-content: flex-end; }
            .message.ai { justify-content: flex-start; }
            .bubble { max-width: 80%; padding: 12px 16px; border-radius: 12px; font-size: 14px; line-height: 1.5; word-break: break-all; }
            .message.user .bubble { background: #3b82f6; color: #fff; border-bottom-right-radius: 2px; }
            .message.ai .bubble { background: #f3f4f6; color: #1f2937; border-bottom-left-radius: 2px; }
            .msg-tools { display: flex; gap: 12px; margin-top: 8px; opacity: 0.6; }
            .msg-tools span { cursor: pointer; font-size: 14px; transition: 0.2s; }
            .msg-tools span:hover { opacity: 1; transform: scale(1.1); }
            .input-area { position: absolute; bottom: 0; left: 0; right: 0; padding: 20px; background: rgba(255,255,255,0.9); backdrop-filter: blur(10px); border-top: 1px solid #e5e7eb; }
            .input-wrapper { display: flex; gap: 10px; background: #fff; border: 1px solid #d1d5db; border-radius: 12px; padding: 10px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.05); }
            .input-wrapper textarea { flex: 1; border: none; outline: none; resize: none; font-size: 14px; height: 24px; font-family: inherit; }
            .input-wrapper button { background: #3b82f6; color: #fff; border: none; border-radius: 8px; padding: 6px 16px; cursor: pointer; font-weight: 500; }
            .input-wrapper button:hover { background: #2563eb; }
            .balance-widget {position: absolute;bottom: 120px;right: 20px;z-index: 999; }
            .balance-widget .whale-icon {
                display: flex;
                align-items: center;
                justify-content: center;
                width: 24px;
                height: 24px;
            }
            .balance-widget .whale-icon svg {
                transition: transform 0.3s ease;
            }
            .balance-widget:hover .whale-icon svg {
                transform: scale(1.15) rotate(-5deg); /* 鼠标悬停时小鲸鱼会微微放大摇摆 */
            }
        </style>
    </head>
    <body>
        <div class="left-panel">
            <h2>📊 系统监控</h2>
            <div class="status-item">
                <label>CPU 占用 <span id="cpu-val">0%</span></label>
                <div class="progress-bg"><div class="progress-bar" id="cpu-bar"></div></div>
            </div>
            <div class="status-item">
                <label>内存占用 <span id="mem-val">0%</span></label>
                <div class="progress-bg"><div class="progress-bar" id="mem-bar"></div></div>
            </div>
            <div class="status-item">
                <label>CPU 温度 <span id="temp-val">0°C</span></label>
                <div class="progress-bg"><div class="progress-bar temp" id="temp-bar"></div></div>
            </div>
            <div class="status-item">
                <label>运行时长 <span id="uptime-val">0h 0m</span></label>
            </div>
            <div style="margin-top: auto; text-align: center; color: #9ca3af; font-size: 12px;">XUN 专属控制台</div>
        </div>
        <div class="right-panel">
            <div class="chat-history" id="chat-history">
                <div class="message ai">
                    <div>
                        <div class="bubble">🍊 我是小橘3号，随时准备为你服务！</div>
                        <div class="msg-tools">
                            <span title="复制" onclick="copyText(this)">📋</span>
                            <span title="刷新" onclick="refreshMsg(this)">🔄</span>
                            <span title="点赞" onclick="likeMsg(this)">👍</span>
                            <span title="踩" onclick="dislikeMsg(this)">👎</span>
                            <span title="播放" onclick="playMsg(this)">🔊</span>
                            <span title="转发" onclick="forwardMsg(this)">↗️</span>
                        </div>
                    </div>
                </div>
            </div>
            <!-- 右下角余额小挂件 -->
            <div class="balance-widget" onclick="fetchBalance()">
                <div class="whale-icon">
                    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="#3b82f6" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M19.5 12c-1.4 0-2.6.8-3.2 2H16v-2c0-3.9-3.1-7-7-7S2 8.1 2 12c0 3.3 2.3 6.1 5.4 6.8.6.1 1.2-.3 1.4-.9.2-.5 0-1.1-.5-1.4-1.4-1-2.3-2.6-2.3-4.4 0-2.8 2.2-5 5-5s5 2.2 5 5v2h-2.2c-.6-1.2-1.8-2-3.2-2-2.2 0-4 1.8-4 4s1.8 4 4 4h7c2.2 0 4-1.8 4-4s-1.8-4-4-4zM8 14c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2z"/>
                    </svg>
                </div>
                <span>余额: <b id="balance-text">加载中...</b></span>
            </div>
            <div class="input-area">
                <div class="input-wrapper">
                    <textarea id="user-input" placeholder="给小橘3号发送消息..." rows="1" onkeydown="if(event.key==='Enter' && !event.shiftKey){event.preventDefault();sendMessage()}"></textarea>
                    <button onclick="sendMessage()">发送</button>
                </div>
            </div>
        </div>
        <script>
            const BOOT_TS = {{ boot_ts }}; // 服务端注入的系统启动时间戳（运行时长推算）

            function updateStatus() {
                // 已修复：读取 /api/status 的嵌套字段 {code, data:{cpu, memory, temperature}}
                fetch('/api/status').then(r => r.json()).then(res => {
                    if (res.code !== 200 || !res.data) return;
                    const d = res.data;
                    document.getElementById('cpu-val').innerText = d.cpu.toFixed(1) + '%';
                    document.getElementById('cpu-bar').style.width = d.cpu + '%';
                    document.getElementById('mem-val').innerText = d.memory.toFixed(1) + '%';
                    document.getElementById('mem-bar').style.width = d.memory + '%';
                    // 温度数值走进度条；"暂无温度"（字符串占位）直接展示、进度条归零
                    if (typeof d.temperature === 'number') {
                        document.getElementById('temp-val').innerText = d.temperature.toFixed(1) + '°C';
                        document.getElementById('temp-bar').style.width = Math.min(d.temperature * 2, 100) + '%';
                    } else {
                        document.getElementById('temp-val').innerText = d.temperature;
                        document.getElementById('temp-bar').style.width = '0%';
                    }
                    let uptimeSec = Math.floor(Date.now()/1000) - BOOT_TS;
                    document.getElementById('uptime-val').innerText = Math.floor(uptimeSec/3600) + 'h ' + Math.floor((uptimeSec%3600)/60) + 'm';
                });
            }
            setInterval(updateStatus, 3000); updateStatus();

            function fetchBalance() {
                // 已修复：读取 /api/balance 的嵌套字段 {code, data:{balance}}
                fetch('/api/balance').then(r => r.json()).then(res => {
                    if (res.code === 200 && res.data) document.getElementById('balance-text').innerText = '¥' + res.data.balance.toFixed(2);
                    else document.getElementById('balance-text').innerText = '查询失败';
                }).catch(() => { document.getElementById('balance-text').innerText = '网络错误'; });
            }
            setInterval(fetchBalance, 60000); fetchBalance();

            function sendMessage() {
                let input = document.getElementById('user-input');
                let text = input.value.trim();
                if (!text) return;
                addMessage('user', text);
                input.value = '';
                fetch('/api/chat', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({message: text})
                }).then(r => r.json()).then(res => addMessage('ai', res.data.reply + ' <br><small>(' + res.data.source + ')</small>'))
                  .catch(err => addMessage('ai', '⚠️ 请求失败: ' + err));
            }

            function addMessage(role, text) {
                let history = document.getElementById('chat-history');
                let div = document.createElement('div');
                div.className = 'message ' + role;
                div.innerHTML = `<div><div class="bubble">${text}</div>${role === 'ai' ? `<div class="msg-tools"><span onclick="copyText(this)">📋</span><span onclick="refreshMsg(this)">🔄</span><span onclick="likeMsg(this)">👍</span><span onclick="dislikeMsg(this)">👎</span><span onclick="playMsg(this)">🔊</span><span onclick="forwardMsg(this)">↗️</span></div>` : ''}</div>`;
                history.appendChild(div);
                history.scrollTop = history.scrollHeight;
            }
            function copyText(el) { navigator.clipboard.writeText(el.closest('.message').querySelector('.bubble').innerText).then(() => alert('✅ 已复制')); }
            function refreshMsg() { alert('🔄 重新生成功能暂未实现'); }
            function likeMsg(el) { el.innerText = '❤️'; alert('👍 感谢反馈！'); }
            function dislikeMsg(el) { el.innerText = '💔'; alert('👎 收到，我会改进的'); }
            function playMsg(el) { let text = el.closest('.message').querySelector('.bubble').innerText; window.speechSynthesis.speak(new SpeechSynthesisUtterance(text)); }
            function forwardMsg() { alert('↗️ 转发功能暂未实现'); }
        </script>
    </body>
    </html>
    ''', boot_ts=_boot_ts())


# ============================ 状态 / 余额 / 聊天 API ============================

# ============================ L0 哨兵心跳接收（T-05 批 2026-11-04） ============================
# 香橙派 l0_sentinel.py 每 XJ3_L0_INTERVAL 秒 POST 一跳。只做极简落盘：
# agent_state/l0_heartbeat.json = {device: {last_seen, net_ok, level, caps}}，
# 让哨兵知道"主控听见了"。不做告警/调度（L0 扩展归后续批次）。
L0_HEARTBEAT_FILE = os.path.join(AGENT_STATE_DIR, "l0_heartbeat.json")


# ══════════ M1 脊柱期（批39，2026-11-06 大当家批复开工）══════════
# 《多端能力协商与设备级调度架构设计草案》M1 落地：注册/心跳能力位/
# 能力视图三端点。协议细节与白名单见 agent_state/mesh_registry.py。
@app.route('/api/identity/status')
def api_identity_status():
    """[批48 / M4] 当前请求身份视图（手机关于页 + 多端调度 UI 的数据源）。

    身份来自 guard 写入的 contextvars：隧道来源由云端盖章 + 本机桥接签名
    判定；回环=造物主；LAN=内部凭证。只读端点，绝不返回 master_secret。
    旧手机不带身份凭证 → level=guest，UI 据此显示「访客设备」。"""
    try:
        from agent_state import identity_manager as _idm
        ident = _idm.current_identity()
        via = ("relay" if getattr(g, "relay", False)
               else ("loopback" if request.remote_addr in ("127.0.0.1", "::1")
                     else "lan"))
        return jsonify({"code": 200, "data": {
            "identity_id": ident,
            "level": _idm.level_of(ident),
            "title": (_idm.CREATOR_TITLE if _idm.is_creator(ident) else "朋友"),
            "display_name": _idm.display_name(ident),
            "via": via,
            "identity_contract": 2}})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/register', methods=['POST'])
def api_mesh_register():
    """设备能力注册（M1）：caps 白名单过滤 + res 余量 + TTL + 自治边界。

    响应含 rejected_caps（野键回显——设备能感知哪些键没被接受）与
    trust 分级（tts.local/asr.embedded=pending，探针验证后 verified）。"""
    try:
        payload = request.get_json(force=True, silent=True) or {}
        from agent_state import mesh_registry as _mesh
        ok, out = _mesh.register(
            device=payload.get("device"),
            caps=payload.get("caps") or [],
            res=payload.get("res") or {},
            ttl=payload.get("ttl"),
            autonomy=payload.get("autonomy") or "local_automaton",
            level=payload.get("level") or "L0",
            meta=payload.get("meta") or {})
        if not ok:
            return jsonify({"code": 400, "error": out}), 400
        return jsonify({"code": 200, "data": out})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/devices')
def api_mesh_devices():
    """能力视图（M1）：注册表×在线判定合并——M2 仲裁器数据源。"""
    try:
        from agent_state import mesh_registry as _mesh
        return jsonify({"code": 200, "data": _mesh.capability_view()})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/prune', methods=['POST'])
def api_mesh_prune():
    """手动清僵尸节点（M3 批42）：body 可带 max_offline_s（默认 48h）。"""
    try:
        payload = request.get_json(force=True, silent=True) or {}
        from agent_state import mesh_registry as _mesh
        removed = _mesh.prune_stale(int(payload.get("max_offline_s")
                                        or 48 * 3600))
        return jsonify({"code": 200, "data": {"removed": removed}})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/ping/<device>', methods=['POST'])
def api_mesh_ping(device):
    """PC→L0 反向探活（M3）：TCP 连设备侧探活端口，防单向假在线。

    L0 agent 注册时 meta 里可带 probe_port（默认 9701）；本端点直连
    设备 LAN IP（需 meta 带 lan_ip）——3s 超时。探活结果不写库（瞬时
    态，设备全景的 online 仍以心跳 90s 窗口为准）。"""
    import socket as _sock
    try:
        from agent_state import mesh_registry as _mesh
        reg = _mesh.load_registry()
        e = reg.get(str(device or "").strip()[:64])
        if not e:
            return jsonify({"code": 404, "error": "设备未注册"}), 404
        meta = e.get("meta") or {}
        lan_ip = str(meta.get("lan_ip") or "")
        port = int(meta.get("probe_port") or 9701)
        if not lan_ip:
            return jsonify({"code": 400,
                            "error": "设备注册未带 lan_ip（agent 需升级）"})
        s = _sock.socket()
        s.settimeout(3)
        t0 = time.time()
        try:
            s.connect((lan_ip, port))
            rtt_ms = round((time.time() - t0) * 1000, 1)
            return jsonify({"code": 200, "data": {
                "device": device, "reachable": True, "rtt_ms": rtt_ms}})
        except Exception as pe:
            return jsonify({"code": 200, "data": {
                "device": device, "reachable": False,
                "error": str(pe)[:80]}})
        finally:
            s.close()
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/auto_dispatch', methods=['POST'])
def api_mesh_auto_dispatch():
    """一句话自动派发（批58，方案 C-A）：老板说人话→规则层拆任务→调度器自动
    选设备仲裁派发。规则打不中=code 200 + tasks 空 + reply 未学会话术
    （诚实不装懂）；门禁与 /api/mesh/dispatch 同级（LV4 造物主）。"""
    try:
        from agent_state import identity_manager as _idm
        if not _idm.is_creator(_idm.current_identity()):
            return jsonify({"code": 403,
                            "error": "派活需要 LV4 造物主设备——"
                                     "请在电脑端重新扫码配对后再试"}), 403
        payload = request.get_json(force=True, silent=True) or {}
        text = str(payload.get("text") or "")
        from agent_state import mesh_intent as _intent
        from agent_state import mesh_scheduler as _sched
        tasks, reply = _intent.parse_intent(text)
        dispatched = []
        base_key = str(payload.get("idempotency_key") or
                       ("auto-%d" % int(time.time())))
        for i, t in enumerate(tasks):
            # [批99-R1] auto_dispatch=creator 本机直发，语义同 dispatch
            # 不带 device——只判高危 cap（确认权不下放），不经跨端代派
            # 租约闸（主控不经闸是本仓统一口径；批99 错过闸把一句话派活
            # 全打死，秘书复验 e2e 实锤）。registry/lease 参数绝不从请求
            # 体透传（接线红线）。
            from agent_state import lease_manager as _lease
            if _lease.is_high_risk_cap(t["cap"]):
                from hitl_token import _log_event
                _log_event("lease", "dispatch_rejected", "high-risk",
                           {"device": "pc-master", "cap": t["cap"],
                            "source": "auto_dispatch"})
                return jsonify({"code": 403, "error":
                                "高危操作（%s）不走租约——确认权只属于"
                                "持私钥设备" % t["cap"]}), 403
            ok, task, created = _sched.submit(
                cap=t["cap"], payload=t["payload"],
                idempotency_key="%s-%d" % (base_key, i),
                meta={"source": "auto_dispatch", "text": text,
                      "desc": t["desc"]})
            if ok:
                dispatched.append(task)
        return jsonify({"code": 200,
                        "data": {"tasks": dispatched, "reply": reply,
                                 "parsed_count": len(dispatched)}})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/dispatch', methods=['POST'])
def api_mesh_dispatch():
    """任务下发（M2）：入队+即时仲裁——幂等键防重复下发。

    [批48 / M4] 造物主门禁：派发属高权限动作，仅 LV4（creator）可发起；
    访客设备（含未重新扫码的旧手机）403 + 人话指引，链路仍可正常读
    devices/tasks、聊天，绝不因门禁断连。

    [批99] M7-B 派活权闸接线：creator 门禁之后、submit 之前过
    check_dispatch_right——高危 cap（system.execute/file.delete/
    shell.run/home.control）恒拒且留痕（确认权只属持私钥设备，
    hitl_token 不认租约）；跨端代派设备须持有效租约（fail-closed，
    架构 5.6「跨端代派须持有效租约」实装）。

    闸的 device 语义（批99 探针定案）：payload 带 device=跨端代派
    （闸按持有者比对，无租约 403）；不带 device=creator 本机直发
    （不经本闸——确认权/派活权源头都在主控，dashboard creator 门禁
    已把关）。registry/lease 参数绝不从请求体透传（秘书批98 接线
    红线：防请求方可控旁路）。"""
    try:
        from agent_state import identity_manager as _idm
        if not _idm.is_creator(_idm.current_identity()):
            return jsonify({"code": 403,
                            "error": "派发任务需要 LV4 造物主设备——"
                                     "请在电脑端重新扫码配对后再试"}), 403
        payload = request.get_json(force=True, silent=True) or {}
        gate_dev = str(payload.get("device") or "").strip()[:64]
        if gate_dev:
            from agent_state import lease_manager as _lease
            ok, reason = _lease.check_dispatch_right(gate_dev,
                                                     payload.get("cap"))
            if not ok:
                return jsonify({"code": 403, "error": reason}), 403
        from agent_state import mesh_scheduler as _sched
        ok, task, created = _sched.submit(
            cap=payload.get("cap"),
            payload=payload.get("payload") or {},
            idempotency_key=payload.get("idempotency_key"),
            deadline=payload.get("deadline_s"),
            meta=payload.get("meta") or {})
        return jsonify({"code": 200, "data": task,
                        "created": created})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/task/report', methods=['POST'])
def api_mesh_task_report():
    """设备任务回报（M2）：done/失败重派/死信+声誉升降。"""
    try:
        payload = request.get_json(force=True, silent=True) or {}
        from agent_state import mesh_scheduler as _sched
        ok, msg = _sched.report(
            task_id=payload.get("task_id"),
            device=payload.get("device"),
            ok=bool(payload.get("ok")),
            result=payload.get("result") or {})
        _code = 200 if ok else 400
        return jsonify({"code": _code, "msg": msg}), _code
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/tasks')
def api_mesh_tasks():
    """任务全景（M2）：状态机可视化+死信队列。"""
    try:
        from agent_state import mesh_scheduler as _sched
        return jsonify({"code": 200, "data": _sched.task_view()})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/mesh/verify', methods=['POST'])
def api_mesh_verify():
    """认证级能力验证（M1 预留）：PC 探针验证通过后 pending→verified。"""
    try:
        payload = request.get_json(force=True, silent=True) or {}
        from agent_state import mesh_registry as _mesh
        ok, msg = _mesh.verify_capability(payload.get("device"),
                                          payload.get("cap"))
        code = 200 if ok else 400
        return jsonify({"code": code, "msg": msg}), code
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/l0/heartbeat', methods=['POST'])
def api_l0_heartbeat():
    try:
        import json as _json
        payload = request.get_json(force=True, silent=True) or {}
        device = str(payload.get("device") or "unknown")[:64]
        # [M1 批39] 注册表续约：指纹一致只续 last_seen+res（省流）；
        # 不一致回 full_sync 指令，设备下次心跳带全量重注册。
        _mesh_hint = {}
        try:
            from agent_state import mesh_registry as _mesh
            _ok, _hint = _mesh.touch(
                device,
                fingerprint=payload.get("caps_hash"),
                res=payload.get("res"))
            if not _ok:
                return jsonify({"code": 404, "error": "未注册",
                                "hint": "register_first"})
            if isinstance(_hint, dict):
                _mesh_hint = _hint   # {mismatch, full_sync} 并入响应
        except Exception as _mesh_e:
            print(f"[mesh] 心跳续约异常（不影响旧链路）: {_mesh_e}")
        try:
            with open(L0_HEARTBEAT_FILE, encoding="utf-8") as f:
                records = _json.load(f)
        except (OSError, ValueError):
            records = {}
        records[device] = {
            "last_seen": int(time.time()),
            "net_ok": bool(payload.get("net_ok")),
            "level": str(payload.get("level") or "L0"),
            "caps": payload.get("caps") or [],
        }
        tmp = L0_HEARTBEAT_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            _json.dump(records, f, ensure_ascii=False, indent=1)
        os.replace(tmp, L0_HEARTBEAT_FILE)
        resp = {"code": 200, "msg": "主控听见了"}
        resp.update(_mesh_hint)   # [M1] caps_hash 不一致时 full_sync=True
        # [M2 批40] 心跳=任务拉取通道：受派任务随心跳下发（零新协议）
        try:
            from agent_state import mesh_scheduler as _sched
            _pending = _sched.pending_for(device)
            if _pending:
                resp["pending_tasks"] = _pending
        except Exception as _sched_e:
            print(f"[mesh] 心跳取任务异常（不影响心跳）: {_sched_e}")
        return jsonify(resp)
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


# ============================ 控制台聊天历史持久化 ============================
# 功能文档 §12 安全增强 / 界面文档 §10.4 近期项：控制台聊天历史此前仅存页面
# 内存、刷新即清空，现与 QQ/网页双通道同口径落盘 agent_state/history_console.json
# （50 条滚动截断），读写直接复用 brain.load_memory / brain.save_memory。
HISTORY_FILE = os.path.join(AGENT_STATE_DIR, "history_console.json")
# 终端 CLI 通道历史（跨组契约 2026-10-01：写端为 xiaoju3.CLI_MEMORY_FILE，
# R3 终端 REPL 每轮落盘；本模块只读展示，文件缺失回退空列表）
TERMINAL_HISTORY_FILE = os.path.join(AGENT_STATE_DIR, "history_terminal.json")


def _read_console_history():
    """读取控制台会话历史（role/content JSON 列表，缺失或损坏返回空列表）。

    2026-10-27 读出即清洗（文件保留原文，消费侧净化）：assistant 剥
    <think> 块（50 条里 25 条带思考原文，r1 逐轮复读形成自激污染——
    "你好"被解读成设备日志分析）、user 剥已消费附件注入块（防线）。
    2026-11-02 双字段升级（真机丢卡案）：剥离的思考原文不再丢弃——提取到
    m["think"] 字段供前端还原折叠胶囊（DeepSeek 对标）；m["content"] 保持
    干净（桌面端回喂历史的模型安全不破）。手机端 POST 不携带历史=零风险。"""
    history = load_memory(HISTORY_FILE)
    for m in history:
        if not isinstance(m, dict):
            continue
        c = m.get("content") or ""
        if m.get("role") == "assistant":
            if "<think>" in c:
                mm = re.search(r"<think>([\s\S]*?)</think>", c, re.IGNORECASE)
                if mm:
                    m.setdefault("think", mm.group(1).strip())
                c = brain._strip_history_think_blocks(c)
            c = brain._fold_stale_device_readouts(c)   # 正文解读轮折叠
            m["content"] = c
        elif m.get("role") == "user" and "【附件 " in c:
            m["content"] = brain._strip_consumed_attachments(c)
    return history


def _append_console_history(user_msg, reply, source, think_secs=None):
    """成功问答后追加用户消息与回复，滚动保留最近 MAX_MESSAGES=50 条。

    assistant 条目额外携带 source（大脑来源标签），供前端渲染"大脑来源"徽标。
    2026-10-10：两条均携带 ts（ISO 时间）——前端 IM 式时间分隔（>5 分钟
    插分隔条）依赖此字段；旧条目无 ts，前端跳过分隔渲染向后兼容。
    2026-11-02 think_secs（丢卡案）：流式分支传入生成耗时（秒）——
    /api/history 还原「已深度思考·用时 N 秒」胶囊的数据源。
    """
    history = _read_console_history()
    _ts = datetime.now().isoformat(sep=" ", timespec="seconds")
    history.append({"role": "user", "content": user_msg, "ts": _ts})
    entry = {"role": "assistant", "content": reply,
             "source": source, "ts": _ts}
    if think_secs:
        entry["think_secs"] = round(float(think_secs), 1)
    if "<think>" in reply:
        # M2.11.4：落库即分离——think 进字段（磁盘持久），content 存剥净
        # 正文（_append 读改写回会把历史行 content 洗净，靠读时提取留不住）。
        mm = re.search(r"<think>([\s\S]*?)</think>", reply, re.IGNORECASE)
        if mm:
            entry["think"] = mm.group(1).strip()
            entry["content"] = brain._strip_history_think_blocks(reply)
    history.append(entry)
    if len(history) > MAX_MESSAGES:
        history = history[-MAX_MESSAGES:]
    save_memory(history, HISTORY_FILE)
    return history


def _clear_console_history():
    """清空控制台会话历史（写回空列表；确认语义由前端 confirm 承担）。"""
    save_memory([], HISTORY_FILE)


# === #319 批 2：灵魂回写端点（分身→核心；多端预留：device_id+protocol_version，
#     token 独立于设备、角色由 XIAOJU3_SOUL_CORE 配置定不焊死拓扑——roadmap §十） ===
# XIAOJU3_SOUL_TOKEN 未配置（缺省空）→ 恒 401=端点关闭，纯现状零行为变化。
@app.route("/api/soul/writeback", methods=["POST"])
def soul_writeback():
    body = request.get_json(silent=True) or {}
    err, reason, zip_bytes, device_id = migration.parse_writeback_request(
        body, request.headers.get("X-Soul-Token", ""),
        (os.environ.get("XIAOJU3_SOUL_TOKEN", "") or "").strip())
    if err is not None:
        return jsonify({"ack": False, "reason": reason}), err
    try:
        # 测试注入钩子（RECENT_ACTIONS_FILE 同款惯例）：XIAOJU3_SOUL_CORE_BASE
        # 指向沙盒目录；生产缺省空=真 agent_state。
        base_dir = (os.environ.get("XIAOJU3_SOUL_CORE_BASE", "").strip()
                    or paths.AGENT_STATE_DIR)
        result = migration.apply_soul_bundle_to_core(
            zip_bytes, base_dir=base_dir,
            device_id=device_id,
            db_path=os.path.join(base_dir, "soul.db"))
    except ValueError as e:
        return jsonify({"ack": False, "reason": str(e)}), 409
    except Exception as e:
        return jsonify({"ack": False, "reason": f"内部异常: {e}"}), 500
    return jsonify({"ack": True, "protocol_version": 1, **result}), 202


# ==================== 灵魂包云备份（M6-② WebDAV 接线，批82） ====================
# 导出灵魂包 → 原子上传 WebDAV（put_atomic 半包永不落正式名）。口令由请求体
# 提供（前端弹窗输入，绝不像 .env 落盘）；WebDAV 未配置=503 人话（不是 500）。
# 令牌门："/api/soul/backup" 加入 LOCAL_TOKEN_SENSITIVE_PREFIXES（备份含全部
# 私有状态=最高敏）。
SOUL_BACKUP_DIR_NAME = "soul_backups"


@app.route("/api/soul/backup", methods=["POST"])
def soul_backup():
    """灵魂包导出+WebDAV 云备份：{passphrase, upload:true} → {code, data}。

    - passphrase 必填（空=400；口令是恢复的唯一钥匙，服务端不留存）；
    - 导出走 soul_pack.export_pack（原子落盘 xiaoju3_data/soul_backups/）；
    - upload=true 且 WebDAV 已配置 → backup_soul_pack 原子上传；未配置时
      仅本地导出并如实返回 uploaded=false（不瞎报成功）；
    - 任何 SoulPackError/WebDAVError → 400/503 人话，绝不静默半成功。
    - 落点实锚：paths.DATA_ROOT/soul_backups/（frozen 生产=exe 所在
      目录——秘书复核观察项，文档据此对齐）。
    - dry_run=true：内存校验+返回 manifest，不落盘不上传（演练/审计
      用，零垃圾包）。"""
    # [锁定] creator gate fail-closed (LV4 only)
    try:
        from agent_state import identity_manager as _idm
        _ident = _idm.current_identity()
        _is_creator = _idm.is_creator(_ident)
    except Exception:
        _is_creator = False
    if not _is_creator:
        return jsonify({"code": 403,
                        "error": "灵魂包备份需要 LV4 造物主设备——"
                                 "请在电脑端控制台操作"}), 403
    body = request.get_json(silent=True) or {}
    passphrase = str(body.get("passphrase") or "")
    want_upload = bool(body.get("upload", True))
    if not passphrase:
        return jsonify({"code": 400,
                        "error": "缺少 passphrase——口令是恢复的唯一钥匙，"
                                 "丢了即灵魂丢失"}), 400
    import soul_pack as _sp
    import webdav_client as _wd
    if body.get("dry_run"):
        # 演练/审计形态：内存校验（收集+manifest+SHA），零落盘零上传
        try:
            picked, absent = _sp.collect_files(paths.DATA_ROOT)
            if not picked:
                return jsonify({"code": 400,
                                "error": "没有可导出的灵魂数据"}), 400
            manifest = _sp.build_manifest(picked, absent)
        except _sp.SoulPackError as e:
            return jsonify({"code": 400, "error": "灵魂包校验失败: %s" % e}), 400
        return jsonify({"code": 200,
                        "data": {"dry_run": True,
                                 "pack_sha256": manifest.get("pack_sha256"),
                                 "files": len(manifest.get("files", [])),
                                 "absent": manifest.get("absent", []),
                                 "uploaded": False}})
    out_dir = os.path.join(paths.DATA_ROOT, SOUL_BACKUP_DIR_NAME)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")   # 顶层 from datetime import datetime
    pack_path = os.path.join(out_dir, "soul-%s.pack" % stamp)
    try:
        manifest = _sp.export_pack(pack_path, paths.DATA_ROOT, passphrase)
    except _sp.SoulPackError as e:
        return jsonify({"code": 400, "error": "灵魂包导出失败: %s" % e}), 400
    result = {"code": 200, "data": {"pack": os.path.basename(pack_path),
                                    "pack_sha256": manifest.get("pack_sha256"),
                                    "pack_size": manifest.get("pack_size"),
                                    "files": len(manifest.get("files", [])),
                                    "absent": manifest.get("absent", []),
                                    "uploaded": False}}
    if not want_upload:
        return jsonify(result)
    if not _wd.enabled():
        result["data"]["note"] = ("WebDAV 未配置（XIAOJU3_WEBDAV_URL/USER/"
                                  "PASS），包已留本地 " + SOUL_BACKUP_DIR_NAME)
        return jsonify(result)
    try:
        remote = _wd.backup_soul_pack(pack_path)
        result["data"]["uploaded"] = True
        result["data"]["remote"] = remote
    except _wd.WebDAVError as e:
        # 上传失败但本地包完好：200+uploaded=false（诚实，不谎报云端成功）
        result["data"]["note"] = "WebDAV 上传失败（本地包已留底）: %s" % e
    return jsonify(result)


# ==================== 灵魂包人读视图（批139，功能 4.5 / UI 6.4a） ====================
# GET /api/soul/human_view?pack=<文件名> → 三行制人读视图（版本/内容/隐私）。
# 红线：只返回 manifest 元数据（文件名/大小/SHA 前 8 位），零解密零正文；
# creator LV4 门 fail-closed（身份链异常=403），与 /api/soul/backup 同级。
# pack 缺省=最新一份 .pack（人只关心"我最近这次备份里有什么"）。


def _soul_pack_dir():
    return os.path.join(paths.DATA_ROOT, SOUL_BACKUP_DIR_NAME)


def _latest_soul_pack():
    """soul_backups 目录里最新的 .pack（mtime 最新）；无包返回 None。"""
    d = _soul_pack_dir()
    if not os.path.isdir(d):
        return None
    packs = [p for p in os.listdir(d) if p.endswith(".pack")]
    if not packs:
        return None
    return max(packs, key=lambda n: os.path.getmtime(os.path.join(d, n)))


@app.route("/api/soul/human_view", methods=["GET"])
def soul_human_view():
    """灵魂包人读视图：manifest 元数据 → 三行制（绝不返回任何正文）。

    - creator 门禁 fail-closed（同 /api/soul/backup：灵魂包元数据也属
      高敏——文件名单本身即隐私结构）；
    - pack 参数只取 basename（防路径穿越），且必须以 .pack 结尾；
    - 包读不出/口令不对不碰——本端点**不解密**：manifest 在加密区内，
      所以人读视图走 export_pack 的**落盘清单副本**不可行，改为现场
      collect_files + build_manifest（与备份同源同清单，零口令零解密）。"""
    # [锁定] creator gate fail-closed (LV4 only)
    try:
        from agent_state import identity_manager as _idm
        _ident = _idm.current_identity()
        _is_creator = _idm.is_creator(_ident)
    except Exception:
        _is_creator = False
    if not _is_creator:
        return jsonify({"code": 403,
                        "error": "灵魂包视图需要 LV4 造物主设备——"
                                 "请在电脑端控制台操作"}), 403
    import soul_pack as _sp
    try:
        picked, absent = _sp.collect_files(paths.DATA_ROOT)
        if not picked:
            return jsonify({"code": 404,
                            "error": "还没有可看的灵魂数据（白名单文件均缺席）"}), 404
        manifest = _sp.build_manifest(picked, absent)
    except _sp.SoulPackError as e:
        return jsonify({"code": 400, "error": "灵魂包校验失败: %s" % e}), 400
    # 条目计数（功能 4.5「每文件多少条」）：活文件只读 COUNT，零内容出户
    entries_by_path = {}
    for rel in _sp.SOUL_FILES:
        p = os.path.join(paths.DATA_ROOT, rel.replace("/", os.sep))
        if os.path.isfile(p):
            entries_by_path[rel] = _sp.count_entries(p)
    try:
        _ver = __import__("xiaoju3").XIAOJU3_VERSION
    except Exception:
        _ver = None
    view = _sp.human_view(manifest, app_version=_ver,
                          entries_by_path=entries_by_path)
    view["absent_count"] = len(absent)
    return jsonify({"code": 200, "data": view})


@app.route("/api/history", methods=["GET"])
def api_history():
    """聊天历史 API：{code, data:{messages:[...]}}（按时间正序）。

    source 参数（2026-10-01 跨组钉死契约，组 R3 终端记录展示依赖）：
    - 缺省：控制台聊天历史 history_console.json（现状不变）；
    - source=terminal：终端 CLI 通道 history_terminal.json（文件缺失返回
      空列表，接口恒 200）；格式与控制台通道一致（纯 [{role, content}]）。

    🔒 P0 隐私红线（2026-11-09 老板令，访客历史泄露事故修复）：聊天历史
    属于造物主私有数据，**只有 LV4 造物主设备可读**。非 creator 一律返回
    空列表（HTTP 200——403 会触发前端错误条，空列表=访客干净登录页），
    绝不泄露任何历史内容。身份由 before_request 的 guard 注入 contextvars，
    无上下文默认访客（identity_manager 兜底口径）。"""
    try:
        from agent_state import identity_manager as _idm
        if not _idm.is_creator(_idm.current_identity()):
            return jsonify({"code": 200, "data": {"messages": []}})
    except Exception:
        # 身份链异常=宁可空也不泄（fail-closed：历史读取的红线方向）
        return jsonify({"code": 200, "data": {"messages": []}})
    if (request.args.get("source") or "").strip().lower() == "terminal":
        return jsonify({"code": 200, "data": {"messages": load_memory(TERMINAL_HISTORY_FILE)}})
    # 🚫 硬性过滤（2026-10-28）：污染轮（设备操作解读/工具日志）不回给前端
    # ——前端会把整份历史随下轮 POST 透传回来喂给大模型
    return jsonify({"code": 200,
                    "data": {"messages": brain.purge_polluted_history(
                        _read_console_history())}})


@app.route("/api/history", methods=["DELETE"])
def api_history_delete():
    """清空控制台聊天历史：返回清空后的空列表结构。

    🔒 P0 隐私红线（2026-11-09）：与 GET 同一身份口径——只有 LV4 造物主
    可清历史。旧写法 @_relay_forbidden 方向反了：挡住经中继的老板手机，
    却对 LAN 访客放行。改为 creator 门禁（访客 403+人话，绝不静默）。"""
    try:
        from agent_state import identity_manager as _idm
        _ident = _idm.current_identity()
        _is_creator = _idm.is_creator(_ident)
    except Exception:
        _is_creator = False   # 身份链异常=宁可拒（写操作 fail-closed）
    if not _is_creator:
        return jsonify({"code": 403,
                        "error": "清空聊天历史需要 LV4 造物主设备——"
                                 "请在电脑端控制台操作"}), 403
    _clear_console_history()
    return jsonify({"code": 200, "data": {"messages": []}})


def _read_cert_alert():
    """P1 证书告警轻读（不触发探测）：读不到/模块缺席一律 None。

    状态接口 2s 轮询——这里绝不做 TLS 握手（网络探测归心跳节流 6h），
    只读心跳已落的结果文件；任何异常都吞掉，不让监控拖垮 dashboard。
    """
    try:
        import cert_monitor
        return cert_monitor.get_status()
    except Exception:
        return None


@app.route("/api/status")
def api_status():
    """系统状态 API：{code, data:{cpu, memory, temperature, timestamp, tts_voice,
    version, creator}}。

    psutil 异常时 cpu/memory 回退 0.0，不让接口 500；temperature 走三平台
    读取链（get_cpu_temp），全失败返回 "暂无温度"；tts_voice 供前端 TTS
    音色选择（组 B 前端契约）；version 为程序版本（安装器方案步 A1，
    源头 xiaoju3.XIAOJU3_VERSION）。
    """
    # ⚡ 批73 性能（cProfile 实测 103.7s/200 次全是 interval=0.5 的 sleep）：
    # cpu_percent(interval=None) 非阻塞读自上次调用以来的均值——本端点 2s
    # 轮询下两次采样间距 ≈ 轮询间隔，读数语义不变（首调返回 0.0 与旧口径
    # 全程阻塞 0.5s 的感知差异不可辨），单次延迟 0.5s → <1ms。
    # 🔧 批75（秘书 P3 审计）：进程启动后首次读数 0.0——兜底：首调时先
    # 发一次阻塞采样打底（仅一次 0.5s，此后永走非阻塞），UI 不再显示 0%。
    # 锚：tests/test_dashboard.py :: StatusApiTests 断言 interval=None。
    global _CPU_WARMED
    try:
        cpu = float(psutil.cpu_percent(interval=None))
        if cpu == 0.0 and not _CPU_WARMED:
            psutil.cpu_percent(interval=0.5)   # 一次阻塞打底
            cpu = float(psutil.cpu_percent(interval=None))
            _CPU_WARMED = True
    except Exception:
        cpu = 0.0
    try:
        vm = psutil.virtual_memory()
        memory = float(vm.percent)
        mem_used_gb = round(vm.used / 1024 ** 3, 1)
        mem_total_gb = round(vm.total / 1024 ** 3, 1)
    except Exception:
        memory = 0.0
        mem_used_gb = mem_total_gb = None
    # 磁盘/电池（UI 三期 v0 SystemCard 真数据，2026-10-26）：遍历本地固定
    # 磁盘（滤光驱/不可访问盘）返回 disks 数组（多盘 ▼ 切换消费）；旧单盘
    # 字段（disk/disk_used/disk_total）保留=首盘口径，兼容既有消费方
    disks = []
    try:
        for part in psutil.disk_partitions():
            if "cdrom" in (part.opts or "").lower():
                continue   # 光驱跳过
            try:
                du_p = psutil.disk_usage(part.mountpoint)
            except Exception:
                continue   # 无介质/权限拒绝：跳过（读卡器空槽等）
            disks.append({
                "name": (part.device or part.mountpoint).replace("\\", ""),
                "used": round(du_p.used / 1024 ** 3, 1),
                "total": round(du_p.total / 1024 ** 3, 1),
                "percent": float(du_p.percent),
            })
    except Exception:
        disks = []
    if disks:
        disk = disks[0]["percent"]
        disk_used_gb = disks[0]["used"]
        disk_total_gb = disks[0]["total"]
    else:
        disk = None
        disk_used_gb = disk_total_gb = None
    battery = None
    try:
        _bat = psutil.sensors_battery()
        if _bat is not None:
            battery = {"percent": round(float(_bat.percent), 1),
                       "plugged": bool(_bat.power_plugged)}
    except Exception:
        battery = None
    return jsonify({
        "code": 200,
        "data": {
            "cpu": cpu,
            "memory": memory,
            "mem_used": mem_used_gb,
            "mem_total": mem_total_gb,
            "disk": disk,
            "disk_used": disk_used_gb,
            "disk_total": disk_total_gb,
            "disks": disks,
            "battery": battery,
            "temperature": get_cpu_temp(),   # 三平台读取链，失败 "暂无温度"
            "timestamp": int(time.time()),
            "tts_voice": TTS_VOICE,          # 前端 TTS 音色（组 B 前端消费）
            "version": XIAOJU3_VERSION,      # 程序版本（步 A1，前端标题徽标）
            "test_build": paths.is_test_build(),   # #222 测试版标志（前端横幅）
            "creator": system_handler.get_creator_name() or None,   # 创作者署名（批次②）
            # P1 中继证书临期告警（2026-11-05 批）：心跳 6h 探测写
            # agent_state/cert_alert.json，此处轻读下发；健康态/无文件为 None
            # ——证书到期=手机+香橙派全断联，必须让人在控制台看得见。
            "cert_alert": _read_cert_alert(),
            # 批156 可选面板开关（前端据此隐藏工具卡片）
            "pool_enabled": _panel_enabled("XIAOJU3_POOL_ENABLED"),
            "brainstorm_enabled": _panel_enabled("XIAOJU3_BRAINSTORM_ENABLED"),
            # 批166：知识库嵌入后端状态（板端/本机/不可用——不许静默失败）
            "embed_backend": _embed_backend_status(),
        }
    })


@app.route("/api/todos")
def api_todos():
    """待办清单 API（2026-10-04 待办提取，docs/TODO_EXTRACT_DESIGN.md §6）：
    {code, data:{todos, pending_count, done_count, last_job}}。

    todos 含全部状态（前端自行分组渲染）；last_job 为最近一次链接提取任务
    状态（todo_extractor 单槽，无任务时 None），卡片据此显示"⏳ 正在阅读"。
    """
    todos = state_manager.get_todos(limit=200)   # 尾巴 G：卡片全量口径（旧默认 50 会截断）
    # 批203：依赖标记（普通列表行内显示「等 N 项 / x/y」；view=next 行另有步号）
    dep_marks = state_manager.todo_dep_marks()
    for _t in todos:
        _m = dep_marks.get(_t.get("id"))
        if _m:
            _t.update(_m)
    pending_count = sum(1 for t in todos if t["status"] == "pending")
    payload_todos = todos
    if request.args.get("view") == "next":
        # 2026-12-03 依赖骨架「接下来」：只回可做项＋依赖标记（不带 view 时
        # 返回结构与现行为完全一致——既有前端零影响）
        payload_todos = state_manager.todos_view_next(limit=200)
        pending_count = len(payload_todos)
    return jsonify({
        "code": 200,
        "data": {
            "todos": payload_todos,
            "pending_count": pending_count,
            "done_count": len(todos) - pending_count,
            "last_job": todo_extractor.last_job(),
            # 尾巴 I：折叠分区（服务端 JSON 承载——WebView2 InPrivate 下
            # localStorage 跨启动即焚，同 first_run 方案 C 口径）
            "collapsed_groups": state_manager.get_todo_collapsed_groups(),
        }
    })


# ==================== M2.7 时间戳防冲突（五雷之三，2026-11-01 秘书令+队长令） ====================
# 双端（控制台/手机 LAN 直连）写同一条待办：写请求带 ts（客户端时钟，秒或毫秒
# 皆可——只比较数值大小）；服务端 last-write-wins 显式化：ts 旧于已存 → 409
# 绝不静默覆盖。无 ts（本机控制台现状调用）→ 直通维持现状。
def _todo_lww_gate(key, body):
    """写前门禁：body 带 ts 且 <= 已存 last-write → 409 Response；否则 None 放行。"""
    ts = body.get("ts") if isinstance(body, dict) else None
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts <= 0:
        return None
    stored = state_manager.get_meta(f"lww:{key}")
    if stored is not None and float(stored) >= float(ts):
        return jsonify({"code": 409,
                        "error": "该待办已被更新的修改写过（last-write-wins），"
                                 "请刷新最新状态后重试"}), 409
    return None


def _todo_lww_commit(key, body):
    """写后落 last-write（只记客户端 ts——客户端时钟单调口径；写失败不落）。"""
    ts = body.get("ts") if isinstance(body, dict) else None
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
        try:
            state_manager.set_meta(f"lww:{key}", str(float(ts)))
        except Exception as e:
            print(f"⚠️ [M2.7] todos last-write 落库失败（不影响本次写）: {e}")


def _todo_write_ts():
    """请求写时间戳（body JSON 优先，query ?ts= 兜底——DELETE 族用）。"""
    body = request.get_json(silent=True) or {}
    if isinstance(body.get("ts"), (int, float)):
        return body
    q = request.args.get("ts")
    if q:
        try:
            return {"ts": float(q)}
        except ValueError:
            pass
    return {}


@app.route("/api/todos/<int:todo_id>/pin", methods=["POST"])
@_relay_forbidden
def api_todo_pin(todo_id):
    """固定优先级开关（2026-10-30 队长拍板）：pin=1 不参与老化/梯队递补，
    永远待在当前档。body {"pin": bool}；零静默假成功。M2.7：带 ts 走 LWW 门。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    pin = body.get("pin")
    if not isinstance(pin, bool):
        return jsonify({"code": 400, "error": "pin 必须是布尔"}), 400
    changed = state_manager.set_todo_pin(todo_id, pin)
    if not changed:
        return jsonify({"code": 404, "error": f"待办 id={todo_id} 不存在"}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    print(f"📌 [待办] id={todo_id} 固定优先级={'开' if pin else '关'}")
    return jsonify({"code": 200, "data": {"id": todo_id, "pin": pin}})


@app.route("/api/todos/collapsed_groups", methods=["POST"])
@_relay_forbidden
def api_todo_collapsed_groups():
    """保存折叠分区列表（2026-10-04 尾巴 I：分区折叠持久化；
    低危 UI 状态写端点，安全口径同 api_todo_done）。M2.7：带 ts 走 LWW 门。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate("collapsed_groups", body)
    if blocked is not None:
        return blocked
    groups = body.get("collapsed_groups")
    if not isinstance(groups, list):
        return jsonify({"code": 400, "error": "collapsed_groups 必须是数组"}), 400
    saved = state_manager.save_todo_collapsed_groups(groups)
    _todo_lww_commit("collapsed_groups", body)
    return jsonify({"code": 200, "data": {"ok": True, "collapsed_groups": saved}})


@app.route("/api/todos/<int:todo_id>/note", methods=["POST"])
@_relay_forbidden
def api_todo_note(todo_id):
    """保存待办说明（2026-10-05 #239 待办说明折叠：编辑模式的 textarea
    保存入口；低危 UI 状态写端点，安全口径同 api_todo_done）。M2.7：ts LWW。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    note = body.get("note")
    if not isinstance(note, str):
        return jsonify({"code": 400, "error": "note 必须是字符串"}), 400
    todo = state_manager.set_todo_note(todo_id, note)
    if todo is None:
        return jsonify({"code": 404, "error": f"待办 #{todo_id} 不存在"}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    return jsonify({"code": 200, "data": {"ok": True, "todo": todo}})


@app.route("/api/todos/<int:todo_id>/done", methods=["POST"])
@_relay_forbidden
def api_todo_done(todo_id):
    """标记待办完成。安全注记（设计稿 §6 如实口径）：dashboard 现绑
    0.0.0.0（§11 遗留④加固候选未落地），LAN 内可匿名调本端点——影响面=
    标记待办完成（低危）；127.0.0.1 加固落地后自动收窄。M2.7：带 ts 走
    LWW 门（旧写 409 防双端覆盖）。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    todo = state_manager.complete_todo(todo_id)
    if not todo:
        return jsonify({"code": 404, "data": {"ok": False}}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    return jsonify({"code": 200, "data": {"ok": True, "todo": todo}})


@app.route("/api/todos/<int:todo_id>/reopen", methods=["POST"])
@_relay_forbidden
def api_todo_reopen(todo_id):
    """把已完成待办翻回未完成（2026-10-04 尾巴 1：复选框取消钩；
    与 done 端点对称的低危写端点，安全口径同 api_todo_done）。M2.7：ts LWW。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    todo = state_manager.reopen_todo(todo_id)
    if not todo:
        return jsonify({"code": 404, "data": {"ok": False}}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    return jsonify({"code": 200, "data": {"ok": True, "todo": todo}})


@app.route("/api/todos/<int:todo_id>/priority", methods=["POST"])
@_relay_forbidden
def api_todo_priority(todo_id):
    """设置待办优先级（2026-10-04 尾巴 C：前端 P0/P1/P2 pill；
    低危写端点，安全口径同 api_todo_done；非法 priority 归一 P1）。
    M2.7：带 ts 走 LWW 门。"""
    body = request.get_json(silent=True) or {}
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    todo = state_manager.set_todo_priority(todo_id, body.get("priority"))
    if not todo:
        return jsonify({"code": 404, "data": {"ok": False}}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    # 时间老化（2026-10-07 拍板④）：手动改档清 effective——手动意图覆盖
    # 自动老化，显示立即回归新设档位
    state_manager.clear_effective_priority(todo_id)
    return jsonify({"code": 200, "data": {"ok": True, "todo": todo}})


@app.route("/api/todos/<int:todo_id>", methods=["DELETE"])
@_relay_forbidden
def api_todo_delete(todo_id):
    """硬删单条待办（2026-10-05 #238：前端垃圾桶仅对已完成项显示、
    window.confirm 二次确认后调用。HTTP 方法用 DELETE 与写系 POST
    区分；安全口径同 api_todo_done（LAN 匿名可达为 §11 遗留④，
    127.0.0.1 加固落地后自动收窄）。M2.7：?ts= 或 body ts 走 LWW 门。"""
    body = _todo_write_ts()
    blocked = _todo_lww_gate(f"todo:{todo_id}", body)
    if blocked is not None:
        return blocked
    ok = state_manager.delete_todo(todo_id)
    if not ok:
        return jsonify({"code": 404, "data": {"ok": False}}), 404
    _todo_lww_commit(f"todo:{todo_id}", body)
    return jsonify({"code": 200, "data": {"ok": True}})


# ==================== 待办依赖骨架（2026-12-03 老板令「先立钢筋」） ====================
# 只立骨架：依赖增删查/环检测/「接下来」视图/最近批次撤销。填肉等老板看框架。

@app.route("/api/todos/<int:todo_id>/deps", methods=["GET"])
def api_todo_deps_get(todo_id):
    """依赖视图：前置/后续、第几步/共几步、等几项（骨架只读，无门禁）。"""
    info = state_manager.get_todo_deps(todo_id)
    if info["status"] == "missing":
        return jsonify({"code": 404, "error": "待办不存在"}), 404
    return jsonify({"code": 200, "data": info})


@app.route("/api/todos/<int:todo_id>/deps", methods=["POST"])
@_relay_forbidden
def api_todo_deps_add(todo_id):
    """加前置依赖：body {depends_on, ts?}；成环→400+人话；写走 LWW 门。"""
    body = request.get_json(silent=True) or {}
    dep = body.get("depends_on")
    if not isinstance(dep, int) or isinstance(dep, bool) or dep <= 0:
        return jsonify({"code": 400, "error": "缺 depends_on（前置待办 id）"}), 400
    blocked = _todo_lww_gate(f"dep:{todo_id}:{dep}", body)
    if blocked is not None:
        return blocked
    ok, err = state_manager.add_todo_dep(todo_id, dep)
    if not ok:
        return jsonify({"code": 400, "error": err}), 400
    _todo_lww_commit(f"dep:{todo_id}:{dep}", body)
    return jsonify({"code": 200, "data": {
        "ok": True, "deps": state_manager.get_todo_deps(todo_id)}})


@app.route("/api/todos/<int:todo_id>/deps/<int:dep_id>", methods=["DELETE"])
@_relay_forbidden
def api_todo_deps_remove(todo_id, dep_id):
    """删前置依赖（骨架：无确认交互，端点级直删）。"""
    ok = state_manager.remove_todo_dep(todo_id, dep_id)
    if not ok:
        return jsonify({"code": 404, "error": "这条依赖关系不存在"}), 404
    return jsonify({"code": 200, "data": {
        "ok": True, "deps": state_manager.get_todo_deps(todo_id)}})


@app.route("/api/todos/undo/<batch_id>", methods=["POST"])
@_relay_forbidden
def api_todo_undo(batch_id):
    """撤销骨架：batch_id 固定传 'last' → 撤最近一个批次（P2 只立骨架）。"""
    if batch_id != "last":
        return jsonify({"code": 400,
                        "error": "骨架期只支持 last（最近一个批次）"}), 400
    result = state_manager.undo_last_todo_batch()
    if not result.get("batch_id"):
        return jsonify({"code": 404, "error": "没有可撤销的改动记录"}), 404
    return jsonify({"code": 200, "data": {"ok": True, **result}})


@app.route("/api/todos/<int:todo_id>/abandon", methods=["POST"])
@_relay_forbidden
def api_todo_abandon(todo_id):
    """放弃（骨架）：status→abandoned（与删除分开，可被 undo 恢复）。"""
    n = state_manager.abandon_todo(todo_id)
    if not n:
        return jsonify({"code": 404, "data": {"ok": False}}), 404
    return jsonify({"code": 200, "data": {"ok": True}})


@app.route("/api/collab/history")
def api_collab_history():
    """协作总线历史（「协作」Tab 回放）：最近 100 条角色消息。"""
    import collab_hub
    return jsonify({"code": 200, "data": {"items": collab_hub.get_hub().snapshot(100)}})


@app.route("/api/collab/send", methods=["POST"])
@_relay_forbidden
def api_collab_send():
    """老板发言/拍板（HITL 卡片与输入框）：写 TASK_BUS [老板拍板] 节 +
    collab_msg 推送回显。空消息 400，零静默假成功。

    [R4-1 总线防伪，M5.5-P0，2026-11-10 秘书红队] 只挂 _relay_forbidden 时，
    本机或拿到 LAN 码的客户端都能写「老板拍板：删除 X」进 TASK_BUS，成本极低
    且能驱动执行方照办。改为 creator 门禁：拍板必须来自 LV4 造物主身份
    （回环本机 / 已验签的 creator 设备），身份链异常一律拒（fail-closed）。"""
    try:
        from agent_state import identity_manager as _idm
        _is_creator = bool(_idm.is_creator(_idm.current_identity()))
    except Exception:
        _is_creator = False
    if not _is_creator:
        return jsonify({"code": 403,
                        "error": "拍板只能由 LV4 造物主设备发出——访客/LAN 客户端"
                                 "无权写入 TASK_BUS，请到电脑端控制台操作"}), 403
    body = request.get_json(silent=True) or {}
    text = str(body.get("text") or "").strip()
    if not text:
        return jsonify({"code": 400, "error": "空消息"}), 400
    import collab_hub
    r = collab_hub.get_hub().emit_boss(text)
    return jsonify(r), (200 if r.get("code") == 200 else 400)


@app.route("/api/first_run/status")
def api_first_run_status():
    """首装判定（安装器方案步 A3）：ENV_FILE 不存在即 first_run。"""
    from first_run import is_first_run  # 延迟导入：非引导场景依赖面零变化
    return jsonify({
        "code": 200,
        "data": {"first_run": is_first_run(), "version": XIAOJU3_VERSION},
    })


@app.route("/api/first_run/probes")
def api_first_run_probes():
    """首装探针聚合（安装器方案步 A3）：四探针并行**只读**探测——
    不写盘、不拉任何服务（NapCat 只检测不拉起），探针实现复用既有函数。"""
    from first_run import is_first_run, run_probes  # 延迟导入同上
    return jsonify({
        "code": 200,
        "data": {"first_run": is_first_run(), "probes": run_probes()},
    })


@app.route("/api/first_run/installer_report")
def api_first_run_installer_report():
    """安装器意向报告（安装器步 B3 消费端，
    docs/INSTALLER_STEP_B3_CONSUMER_DESIGN.md）：只读展示安装期硬件建议
    与三组件意向。独立于 probes（探针是运行态带网络超时；报告读盘即时），
    各自独立降级——文件缺失（便携/直跑/升级后）返回 available:False，
    前端 hints 块保持隐藏。"""
    from first_run import read_installer_report  # 延迟导入：非引导场景依赖面零变化
    return jsonify({
        "code": 200,
        "data": read_installer_report(),
    })


@app.route("/api/standing_orders")
def api_standing_orders():
    """批112 UI 6.5 数据源（引擎出数据、前端零解析——UI 文档 v5 落点口径）：
    返回自主边界四段条目（含原文行号）+ 生效状态 + 保守回落标志。"""
    import proactive
    so = proactive.load_standing_orders()
    sections = []
    lines = so.get("lines") or {}
    for name, items in (so.get("sections") or {}).items():
        nos = (lines.get(name) or [])
        sections.append({
            "name": name,
            "items": [{"text": t, "line": nos[i] if i < len(nos) else None}
                      for i, t in enumerate(items)],
        })
    return jsonify({
        "code": 200,
        "data": {"valid": bool(so.get("valid")),
                 "fallback": not bool(so.get("valid")),
                 "reason": so.get("reason") or "",
                 "sections": sections},
    })


def _hitl_target_label(args):
    """pending 脱敏目标标签：路径类参数只出末级目录/文件名（同
    tools._audit_safe_item 的键集再放宽 dir/folder），绝不含完整路径——
    手机确认卡与推送文案共用（卡与推送绝不带命令原文/完整参数红线）。"""
    import re as _re
    if not isinstance(args, dict):
        return ""
    for k, v in args.items():
        if isinstance(v, str) and any(t in k.lower() for t in
                ("path", "dir", "file", "target", "folder")):
            v = v.strip().strip('"')
            if v:
                parts = [p for p in _re.split(r"[\\/]+", v) if p]
                return (parts[-1] if parts else "")[:40]
    return ""


@app.route("/api/hitl/pending", methods=["GET"])
def api_hitl_pending():
    """手机确认卡数据源（阶段3）：只返回脱敏字段——工具名/目标末级名/
    到期时间/args_digest(sha256前16)/nonce/ticket(五元组签名原料)。
    绝不返回命令原文与完整参数（脱敏红线）；顺带 sweep 超时票。"""
    import time as _time
    import base64 as _b64
    import tools
    import hitl_token
    try:
        tools._hitl_manager().sweep_expired()
    except Exception:
        pass   # 巡检失败不阻塞清单返回（卡侧另有本地超时兜底）
    now = _time.time()
    items = []
    for nonce, entry in list(tools._HITL_PENDING.items()):
        sess = entry.get("sess")
        if sess is None:
            continue
        # 只列预留态票；expired/已取消/已确认消费的一律出簿不返回
        # （sweep 已置 CANCELLED 时 expired() 二次调用返 False，须再判 state）
        if sess.expired(now=now) or sess.state != hitl_token.RESERVED:
            tools._HITL_PENDING.pop(nonce, None)
            continue
        try:
            ticket_b64 = _b64.b64encode(sess._ticket_bytes()).decode("ascii")
        except Exception:
            continue
        items.append({
            "nonce": sess.nonce.hex(),
            "ticket": ticket_b64,
            "tool": str(sess.tool)[:40],
            "args_digest": str(getattr(sess, "args_digest", ""))[:16],
            "target": _hitl_target_label(entry.get("args")),
            "exp": int(sess.exp_ts),
            "ttl_left": max(0, int(sess.exp_ts - now)),
        })
    items.sort(key=lambda x: x["exp"])
    return jsonify({"code": 200,
                    "data": {"items": items, "server_ts": int(now)}})


@app.route("/api/hitl/confirm", methods=["POST"])
def api_hitl_confirm():
    """批112 HITL 闭环确认端点：手机签名回传 → 验签 → 单向执行。

    入参 JSON：{nonce(hex str), signature(base64), device_id?(可选)}。
    验签失败/未预留/重放一律 fail-closed；只有票据真正 EXECUTED 才
    code=200，调用方据此放行高危动作本体。"""
    data = request.get_json(silent=True) or {}
    nonce_hex = str(data.get("nonce") or "").strip()
    signature = str(data.get("signature") or "").strip()
    device_id = data.get("device_id")
    if not nonce_hex or not signature:
        return jsonify({"code": 400, "error": "缺 nonce 或 signature"}), 400
    try:
        nonce = bytes.fromhex(nonce_hex)
    except ValueError:
        return jsonify({"code": 400, "error": "nonce 不是合法 hex"}), 400
    import tools
    st, msg, tool, args = tools.hitl_confirm_and_execute(
        nonce, signature, device_id)
    import hitl_token
    code = 200 if st == hitl_token.EXECUTED else 403
    return jsonify({"code": code, "data": {"state": st, "message": msg,
                                           "tool": tool}}), code


@app.route("/api/hitl/pubkey", methods=["POST"])
def api_hitl_pubkey():
    """批112 手机配对注册公钥：{device_id, public_key(base64)}。"""
    data = request.get_json(silent=True) or {}
    device_id = str(data.get("device_id") or "").strip()
    public_key = str(data.get("public_key") or "").strip()
    if not device_id or not public_key:
        return jsonify({"code": 400, "error": "缺 device_id 或 public_key"}), 400
    import tools
    ok = tools.hitl_register_pubkey(device_id, public_key)
    if not ok:
        return jsonify({"code": 500, "error": "公钥注册失败"}), 500
    return jsonify({"code": 200, "data": {"registered": device_id}})


@app.route("/api/selfcheck")
def api_selfcheck():
    """安装体检（批106，机箱原则）：只读复用 install_gate scan+judge，
    结论翻成人话。与 xiaoju3.exe --install-check 同一实现
    （install_selfcheck.run），报告同时落盘 xiaoju3_data/install_selfcheck.txt。
    依赖面：install_selfcheck/install_gate 均 stdlib，零新增依赖。"""
    import install_selfcheck
    try:
        result = install_selfcheck.run()
    except Exception as e:   # 体检自身异常：如实报错，不许伪造通过
        return jsonify({"code": 500, "error": f"体检执行失败：{e}"}), 500
    try:
        install_selfcheck.save_report(result)
    except Exception:
        pass   # 落盘失败不阻塞接口返回（报告文件是附加出口）
    return jsonify({"code": 200, "data": result})


@app.route("/api/first_run/complete", methods=["POST"])
@_relay_forbidden
def api_first_run_complete():
    """首装完成落盘（安装器方案步 A4a）：
    - env 子集直调 save_env_file（A2 四防线：39 键白名单硬边界、单槽备份、
      原子落盘、增量合并）；OSError → 500 + 中文 error（原子性保证原文件不损）；
    - autostart=true 时写 HKCU Run 自启键，失败降级 warning 不落 500
      （自启非关键路径）；
    - first_run 翻转零状态代码：.env 落盘即自然变 false（is_first_run 判定
      即文件存在性）。"""
    from autostart import write as autostart_write  # 延迟导入同上
    from first_run import is_first_run
    from xiaoju3 import save_env_file

    payload = request.get_json(silent=True) or {}
    env_updates = payload.get("env") or {}
    want_autostart = bool(payload.get("autostart"))
    warning = None
    try:
        written, skipped, _ = save_env_file(env_updates)
    except OSError as e:
        return jsonify({"code": 500,
                        "error": f"配置保存失败：{e}（原配置未改动，可重试）"}), 500
    if want_autostart:
        try:
            if not autostart_write():
                warning = ("开机自启写入未成功（非 Windows 或权限不足），"
                           "可稍后在设置页重试")
        except Exception as e:  # 自启失败绝不阻塞首装完成
            warning = f"开机自启写入异常：{e}"
    from first_run import clear_skipped, is_first_run  # 延迟导入同上
    clear_skipped()   # 完成落盘顺手清跳过标记（存在才清，幂等）
    return jsonify({
        "code": 200,
        "data": {"written": written, "skipped": skipped,
                 "first_run": is_first_run(), "warning": warning},
    })


@app.route("/api/first_run/skip", methods=["POST"])
def api_first_run_skip():
    """跳过首装引导（安装器方案步 A4b/C：后端文件承载跳过标记，弃用
    localStorage——浏览器/WebView2 容器差异免疫）。写
    xiaoju3_data/.first_run_skipped 后 first_run 自然翻转为 False。"""
    from first_run import is_first_run, mark_skipped  # 延迟导入同上
    mark_skipped()
    return jsonify({
        "code": 200,
        "data": {"first_run": is_first_run(), "version": XIAOJU3_VERSION},
    })


def _balance_fallback(error):
    """余额兜底结构：余额回退 0.0 并附错误提示（前端据此展示失败态）。"""
    return jsonify({
        "code": 500,
        "error": error,
        "data": {"balance": 0.0, "currency": "CNY", "today_usage": 0.0, "is_peak": False},
    })


# ==================== 主动性引擎 API（#271③ Phase 1 批 2，2026-10-13） ====================

@app.route("/api/proactive/recent")
def api_proactive_recent():
    """「你刚才想说什么」审计查询（#316 落地，design_271c_phase1.md §3.1）。

    只读不设门（GET 日常查看，拍板②）；引擎关/模块缺席 → enabled:false
    （前端显「未启用」）。proactive.db 只读查询，异常 500 不崩。"""
    try:
        import proactive
    except ImportError:
        return jsonify({"code": 200, "data": {"enabled": False}})
    if not proactive.proactive_enabled():
        return jsonify({"code": 200, "data": {"enabled": False}})
    try:
        # limit 可选参数（#UI 三层视图批：日汇总聚合需跨天全量，默认 50）
        try:
            limit = max(1, min(5000, int(request.args.get("limit", "50"))))
        except (TypeError, ValueError):
            limit = 50
        proactive._connect().close()   # 确保表存在（空库首查 200 而非 500）
        con = sqlite3.connect(proactive._db_path(), timeout=3.0)
        rows = con.execute(
            "SELECT ts, action, decision, reason, COALESCE(events, '')"
            " FROM proactive_log ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()
        today = datetime.now().strftime("%Y-%m-%d")
        data = {
            "enabled": True,
            "recent": [{"ts": r[0], "action": r[1], "decision": r[2],
                        "reason": r[3], "events": r[4]} for r in rows],
            "today_fire_count": proactive._today_fire_count(con, today),
            "daily_limit": proactive._daily_limit(con),
            "sense_enabled": proactive.get_sense_enabled(),
            # 批135：滑动累计阈值/自定义黑名单/「小橘察觉」结论（脱敏红线②：
            # 只有结论文案，无进程名/窗口标题）
            "work_budget_min": proactive.get_work_budget_min(),
            "custom_blacklist": ",".join(proactive.get_custom_blacklist()),
            "sense_notes": proactive.get_sense_notes(limit=10),
        }
        con.close()
        st = proactive._load_state(datetime.now())
        data["tension"] = st["tension"]
    except Exception as e:
        return jsonify({"code": 500, "error": f"审计读取失败: {e}"}), 500
    return jsonify({"code": 200, "data": data})


@app.route("/api/proactive/config", methods=["POST"])
def api_proactive_config():
    """每日配额 N 写入（admin=Lv.3+ 门，拍板②；频率=行为性格级配置防
    误改）。proactive_meta 存储，下一 tick 即生效零重启；越界 400。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：主动性频率调节"
                        "需要 Lv.3（代码编写者）权限"}), 403
    body = request.get_json(silent=True) or {}
    try:
        import proactive
    except ImportError:
        return jsonify({"code": 404, "error": "主动性引擎未安装"}), 404
    n = proactive.set_daily_limit(body.get("daily_limit"))
    if n is None:
        return jsonify({"code": 400,
                        "error": "daily_limit 须为 1-50 的整数"}), 400
    # 批134：高级感知总开关（可选字段；缺省不动现值）
    if "sense_enabled" in body:
        proactive.set_sense_enabled(bool(body.get("sense_enabled")))
    # 批135：滑动累计阈值 + 自定义黑名单（可选字段；写口统一本地配置）
    work_budget = None
    if "work_budget_min" in body:
        work_budget = proactive.set_work_budget_min(body.get("work_budget_min"))
        if work_budget is None:
            return jsonify({"code": 400,
                            "error": "work_budget_min 须为 15-480 的分钟数"}), 400
    if "custom_blacklist" in body:
        proactive.set_custom_blacklist(str(body.get("custom_blacklist") or ""))
    return jsonify({"code": 200, "data": {
        "daily_limit": n,
        "sense_enabled": proactive.get_sense_enabled(),
        "work_budget_min": proactive.get_work_budget_min(),
        "custom_blacklist": ",".join(proactive.get_custom_blacklist())}})


# ==================== 自动更新 API（批145：检查/下载/确认三段，绝不静默装） ====================
import tempfile   # noqa: E402  更新下载待确认区用（批145）

@app.route("/api/update/status", methods=["GET"])
def api_update_status():
    """更新器状态（只读）：待确认包/最近错误/开关。前端轮询展示。"""
    try:
        import updater
    except ImportError:
        return jsonify({"code": 404, "error": "更新器未安装"}), 404
    return jsonify({"code": 200, "data": {
        "enabled": updater.update_enabled(),
        "pending": bool(updater.pending_update()),
        "last_error": updater._STATE.get("last_error", "")}})


@app.route("/api/update/check", methods=["POST"])
def api_update_check():
    """检查更新（Lv.3+）：拉 latest.json 多源+验签；只报结果不下载。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：检查更新需要 Lv.3 权限"}), 403
    try:
        import updater
    except ImportError:
        return jsonify({"code": 404, "error": "更新器未安装"}), 404
    m = updater.fetch_latest_manifest()
    if not m:
        return jsonify({"code": 200, "data": {"found": False,
                                              "error": "全部更新源不可达或验签失败"}})
    return jsonify({"code": 200, "data": {"found": True,
                                          "version": m.get("version"),
                                          "sha256": m.get("sha256"),
                                          "download_urls": m.get("download_urls", [])}})


@app.route("/api/update/download", methods=["POST"])
def api_update_download():
    """下载新版到待确认区（Lv.3+；多源竞速+SHA256；完成后仍需确认才装）。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：下载更新需要 Lv.3 权限"}), 403
    body = request.get_json(silent=True) or {}
    urls = body.get("download_urls") or []
    sha = str(body.get("sha256", ""))
    if not urls or not sha:
        return jsonify({"code": 400, "error": "缺少 download_urls/sha256"}), 400
    try:
        import updater
    except ImportError:
        return jsonify({"code": 404, "error": "更新器未安装"}), 404
    dest_dir = updater.pending_update() and os.path.dirname(
        updater.pending_update()) or tempfile.gettempdir()
    path = updater.stage_setup_download(urls, sha, dest_dir)
    if path:
        return jsonify({"code": 200, "data": {"staged": path}})
    return jsonify({"code": 502, "error": updater._STATE.get("last_error", "下载失败")}), 502


@app.route("/api/update/confirm", methods=["POST"])
def api_update_confirm():
    """老板确认安装（Lv.3+）：返回静默安装命令行由前端展示/执行——绝不静默自动执行。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：确认安装需要 Lv.3 权限"}), 403
    try:
        import updater
    except ImportError:
        return jsonify({"code": 404, "error": "更新器未安装"}), 404
    cmd = updater.confirm_and_install()
    if not cmd:
        return jsonify({"code": 409, "error": "没有待确认的更新包"}), 409
    return jsonify({"code": 200, "data": {"cmd": cmd,
                                          "note": "确认后应用将停机执行静默安装并重启"}})


@app.route("/api/update/selftest", methods=["POST"])
def api_update_selftest():
    """更新器自检（批147：打包后点击验证不崩溃）：公钥可解析、签名往返、
    源可达性探测——全程本地/一次性探测，零 token、不下载。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：自检需要 Lv.3 权限"}), 403
    try:
        import updater
    except ImportError:
        return jsonify({"code": 404, "error": "更新器未安装"}), 404
    checks = {"key_parse": False, "sign_roundtrip": False, "sources": []}
    try:
        import binascii
        import nacl.signing
        binascii.unhexlify(updater.UPDATE_PUBLIC_KEY_HEX)
        checks["key_parse"] = True
    except Exception:
        pass
    try:
        import nacl.signing
        sk = nacl.signing.SigningKey.generate()
        vk_hex = sk.verify_key.encode().hex()
        sha = "00" * 32
        sig = sk.sign(("t:%s" % sha).encode()).signature.hex()
        orig = updater.UPDATE_PUBLIC_KEY_HEX
        updater.UPDATE_PUBLIC_KEY_HEX = vk_hex
        try:
            checks["sign_roundtrip"] = updater._verify_signature("t", sha, sig)
        finally:
            updater.UPDATE_PUBLIC_KEY_HEX = orig
    except Exception:
        pass
    try:
        import urllib.request
        for name, url in (("github", "https://raw.githubusercontent.com/"
                           "Xun201/xiaoju3-agent/main/update/latest.json"),
                          ("ghfast", "https://ghfast.top/")):
            try:
                req = urllib.request.Request(url, method="HEAD")
                urllib.request.urlopen(req, timeout=4)
                checks["sources"].append({"name": name, "alive": True})
            except Exception:
                checks["sources"].append({"name": name, "alive": False})
    except Exception:
        pass
    return jsonify({"code": 200, "data": checks})


# ==================== 算力池 + 脑暴 API（批154，Lv.3 门） ====================

@app.route('/api/pool/status', methods=['GET'])
def api_pool_status():
    """算力池全景：节点画像+打分+待派发（只读，登录即可看）。"""
    if not _panel_enabled("XIAOJU3_POOL_ENABLED"):
        return jsonify({"code": 403, "error": "算力池面板已在设置中关闭"
                        "（XIAOJU3_POOL_ENABLED=0）"}), 403
    try:
        import compute_pool
        nodes = compute_pool.all_nodes()
        for n in nodes:
            s, d = compute_pool.score_node(n)
            n['score'] = s
            n['detail'] = d
        return jsonify({"code": 200, "data": {
            "nodes": nodes, "pending": compute_pool.pending_list(),
            "battery_floor": compute_pool.BATTERY_FLOOR_PCT}})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


def _embed_backend_status():
    """批166：知识库嵌入后端状态——优先读运行中的插件实例（plugin_loader
    里的健康度才是活值）；loader 没有时回退读文件，但必须显式标注
    source=文件兜底（非运行态）——不许让兜底值伪装成运行态（批170 纪律）。"""
    try:
        import plugin_loader
        rec = plugin_loader.loaded_plugins().get("doc_ingest")
        mod = (rec or {}).get("module")
        if mod is not None and hasattr(mod, "embed_status"):
            st = mod.embed_status()
            st["source"] = "运行态（plugin_loader 活实例）"
            return st
        # 兜底：插件未装载（测试哨兵关插件等场景）直接读文件
        import importlib.util as _iu
        _p = os.path.join(AGENT_STATE_DIR, "plugins", "doc_ingest.py")
        spec = _iu.spec_from_file_location("doc_ingest_status", _p)
        mod = _iu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        st = mod.embed_status()
        st["source"] = "文件兜底（非运行态）"
        return st
    except Exception as e:
        return {"state": "未知", "source": "异常", "error": str(e)[:120]}


def _panel_enabled(key):
    """批156：可选面板开关（env 控制，默认开；值 0/false/off 为关）。"""
    return str(os.environ.get(key, "1")).strip().lower() not in (
        "0", "false", "off", "no")


@app.route('/api/pool/dispatch', methods=['POST'])
def api_pool_dispatch():
    """跨端派发（Lv.3+；宽限 8s 可取消；高危 cap 走既有 HITL 拒绝）。"""
    if not _panel_enabled("XIAOJU3_POOL_ENABLED"):
        return jsonify({"code": 403, "error": "算力池面板已在设置中关闭"
                        "（XIAOJU3_POOL_ENABLED=0）"}), 403
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：算力池派发需要 Lv.3 权限"}), 403
    body = request.get_json(force=True, silent=True) or {}
    cap = str(body.get("cap") or "").strip()
    if not cap:
        return jsonify({"code": 400, "error": "缺少 cap"}), 400
    from agent_state import lease_manager as _lease
    if _lease.is_high_risk_cap(cap):
        return jsonify({"code": 403, "error": "高危任务不走算力池通道，"
                        "请走 HITL 强确认链"}), 403
    try:
        import compute_pool

        def _dispatch(node, cap_, payload_):
            from agent_state import mesh_scheduler as _sched
            ok, task, _created = _sched.submit(
                cap=cap_, payload=dict(payload_ or {},
                                       device=node, meta={"pool": True}))
            return ok

        payload = body.get("payload") or {}
        payload.setdefault("meta_target", body.get("need") or "generic")
        grace = int(body.get("grace_s", 8))
        did = compute_pool.stage_dispatch(cap, payload, _dispatch, grace=grace)
        if not did:
            return jsonify({"code": 409, "error": "无可用节点（离线/低电/资源不足）"}), 409
        return jsonify({"code": 200, "data": {"dispatch_id": did,
                        "node": compute_pool.pick_node(cap=cap),
                        "grace_s": grace}})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/pool/cancel/<dispatch_id>', methods=['POST'])
def api_pool_cancel(dispatch_id):
    """宽限期内取消派发（toast「点此可取消」的消费端）。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足"}), 403
    try:
        import compute_pool
        ok = compute_pool.cancel_pending(dispatch_id)
        code = 200 if ok else 404
        return jsonify({"code": code, "data": {"cancelled": bool(ok)}}), code
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route('/api/localmodel/status', methods=['GET'])
def api_localmodel_status():
    """本地模型驻留状态（Lv.3+）：Ollama /api/ps 转人话。

    显存/内存占用按模型逐个上报（size_vram=当前驻留字节）；unload 后
    models=[] 即「已让出资源」的实证形态。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足"}), 403
    try:
        import requests as _rq
        from urllib.parse import urlsplit as _usplit
        from xiaoju3 import LOCAL_URL as _lurl
        _parts = _usplit(_lurl)
        base = _parts.scheme + "://" + _parts.netloc  # origin（:11434）
        r = _rq.get(base + "/api/ps", timeout=4)
        models = (r.json() or {}).get("models", []) if r.ok else []
    except Exception as e:
        return jsonify({"code": 502,
                        "error": "本地 Ollama 不可达: %s" % e}), 502
    out = []
    for m in models:
        out.append({"name": m.get("name"),
                    "size_vram_mb": round(
                        (m.get("size_vram") or 0) / 1048576, 1),
                    "expires_at": m.get("expires_at")})
    return jsonify({"code": 200, "data": {"models": out,
                    "resident_count": len(out),
                    "total_vram_mb": round(sum(m["size_vram_mb"]
                                               for m in out), 1)}})


@app.route('/api/localmodel/unload', methods=['POST'])
def api_localmodel_unload():
    """休眠本地模型/清空显存（Lv.3+）：对每个已载模型发 keep_alive=0
    的最小生成请求——Ollama 语义=推理完立即卸载该模型。

    副作用如实：下一次主脑对话首答会重载模型（5-8s 卡顿），按钮文案
    已向用户说明「休眠后小橘下一次回复会慢几秒」。"""
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足"}), 403
    try:
        import requests as _rq
        from urllib.parse import urlsplit as _usplit
        from xiaoju3 import LOCAL_URL as _lurl
        _parts = _usplit(_lurl)
        base = _parts.scheme + "://" + _parts.netloc  # origin（:11434）
        ps = _rq.get(base + "/api/ps", timeout=4)
        names = [m.get("name") for m in
                 ((ps.json() or {}).get("models", []) if ps.ok else [])]
    except Exception as e:
        return jsonify({"code": 502,
                        "error": "本地 Ollama 不可达: %s" % e}), 502
    unloaded, failed = [], []
    for name in names:
        try:
            # 1 token 空对话 + keep_alive=0 = 立即卸载（Ollama 官方语义）
            _rq.post(base + "/api/generate",
                     json={"model": name, "prompt": "", "keep_alive": 0,
                           "stream": False, "options": {"num_predict": 1}},
                     timeout=30)
            unloaded.append(name)
        except Exception as e:
            failed.append({"name": name, "error": str(e)[:120]})
    return jsonify({"code": 200, "data": {"unloaded": unloaded,
                    "failed": failed,
                    "note": "已休眠 %d 个模型；下一次对话首答会慢几秒（重载）"
                            % len(unloaded)}})


@app.route('/api/brainstorm/generate', methods=['POST'])
def api_brainstorm_generate():
    """本地发散（Lv.3+；零云端——Ollama 127.0.0.1 only，批153 红线）。"""
    if not _panel_enabled("XIAOJU3_BRAINSTORM_ENABLED"):
        return jsonify({"code": 403, "error": "发散脑暴面板已在设置中关闭"
                        "（XIAOJU3_BRAINSTORM_ENABLED=0）"}), 403
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：脑暴需要 Lv.3 权限"}), 403
    body = request.get_json(force=True, silent=True) or {}
    topic = str(body.get("topic") or "").strip()
    if not topic:
        return jsonify({"code": 400, "error": "缺少 topic"}), 400
    try:
        import brainstorm
        ideas = brainstorm.generate(topic)
        return jsonify({"code": 200, "data": {"ideas": ideas,
                        "tag": brainstorm.DIVERGENCE_TAG}})
    except Exception as e:
        return jsonify({"code": 502, "error": "本地 Ollama 不可达: %s" % e}), 502


@app.route('/api/brainstorm/evaluate', methods=['POST'])
def api_brainstorm_evaluate():
    """云端收敛（Lv.3+；仅用户勾选后手动触发；payload≤10×100 字）。"""
    if not _panel_enabled("XIAOJU3_BRAINSTORM_ENABLED"):
        return jsonify({"code": 403, "error": "发散脑暴面板已在设置中关闭"
                        "（XIAOJU3_BRAINSTORM_ENABLED=0）"}), 403
    if main.permission_manager.level_value() < 3:
        return jsonify({"code": 403, "error": "权限不足：评估需要 Lv.3 权限"}), 403
    body = request.get_json(force=True, silent=True) or {}
    selected = body.get("selected") or []
    if not selected:
        return jsonify({"code": 400, "error": "未勾选任何点子"}), 400
    try:
        import brainstorm
        import brain
        msgs = brainstorm.evaluate_messages(selected)
        report = brain.ask_cloud(msgs)
        brainstorm.save_selection(body.get("topic") or "", selected,
                                  data_dir=os.path.join("agent_state"))
        return jsonify({"code": 200, "data": {"report": report}})
    except Exception as e:
        return jsonify({"code": 502, "error": str(e)}), 502


# ==================== 小工具面板只读 API（#UI 批 2，2026-10-14） ====================

@app.route("/api/memory/list")
@_relay_forbidden
def api_memory_list():
    """长期记忆清单（小工具面板「记忆查看」卡，只读）。

    内容+V2 权重字段（weight/emotion_tag/sink_status/emotional_impact/
    access_count，#297 批 1 schema）+ id（#363 记忆管理面板删除定位）
    ——近期 100 条，新在前。"""
    try:
        from agent_state.state_manager import state_manager
        rows = state_manager.get_recent_memories(limit=100)
    except Exception as e:
        return jsonify({"code": 500, "error": f"记忆读取失败: {e}"}), 500
    # get_recent_memories 只回 (category, content)——V2 字段单独查
    items = []
    try:
        import sqlite3 as _sq
        conn = _sq.connect(state_manager.memory_db, timeout=3.0)
        raw = conn.execute(
            "SELECT id, category, content, weight, emotion_tag, sink_status,"
            " emotional_impact, access_count, timestamp FROM memories"
            " ORDER BY id DESC LIMIT 100").fetchall()
        conn.close()
        items = [{"id": r[0], "category": r[1], "content": r[2],
                  "weight": r[3], "emotion_tag": r[4], "sink_status": r[5],
                  "emotional_impact": r[6], "access_count": r[7],
                  "timestamp": r[8]} for r in raw]
    except Exception:
        pass   # V2 字段读失败降级为基础形态
    if not items:
        items = [{"id": None, "category": c, "content": t, "weight": 1.0,
                  "emotion_tag": "neutral", "sink_status": "active",
                  "emotional_impact": 0.0, "access_count": 0,
                  "timestamp": ""} for c, t in rows]
    return jsonify({"code": 200, "data": {"items": items,
                                          "total": len(items)}})


@app.route("/api/memory/delete", methods=["POST"])
@_relay_forbidden
def api_memory_delete():
    """删除单条长期记忆（#363 记忆管理面板一期，队长 2026-10-30 拍板）。

    对齐 Today Living Memory「可删」：body {"id": int}，物理删除（记忆是
    用户资产，用户有权删——显式用户动作，与幻觉清洗不同）；返回剩余条数。
    id 非法/不存在=400/404，绝不静默假成功。"""
    from agent_state.state_manager import state_manager
    body = request.get_json(silent=True) or {}
    try:
        mid = int(body.get("id"))
    except (TypeError, ValueError):
        return jsonify({"code": 400, "error": "缺少有效 id"}), 400
    try:
        import sqlite3 as _sq
        conn = _sq.connect(state_manager.memory_db, timeout=3.0)
        cur = conn.execute("DELETE FROM memories WHERE id = ?", (mid,))
        conn.commit()
        left = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        conn.close()
    except Exception as e:
        return jsonify({"code": 500, "error": f"删除失败: {e}"}), 500
    if cur.rowcount == 0:
        return jsonify({"code": 404, "error": f"记忆 id={mid} 不存在"}), 404
    print(f"🗑 [记忆面板] 已删除长期记忆 id={mid}（剩余 {left} 条）")
    return jsonify({"code": 200, "data": {"deleted_id": mid, "left": left}})


# ==================== 记忆管理面板（主线，2026-12-01 老板拍板） ====================
# 设计稿：_dev/specs/spec_20261201_1240_记忆管理面板设计.md
# 只读：本段零写入路径，不给「直删」按钮（删除只走遗忘权流程）。
# 四块＝记忆家底 / 最近召回 / 遗忘痕迹 / 健康灯；每块独立成败，
# 取不到就返回 {"ok": false, "error": ...}，前端显示「暂时取不到」而**不是 0**。

def _mem_overview_db(db_path):
    """记忆家底 + 墓碑（只读短连接）。返回 (block_dict) 或抛异常。"""
    import sqlite3 as _sq
    conn = _sq.connect(db_path, timeout=3.0)
    try:
        total = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        today = time.strftime("%Y-%m-%d")
        today_new = conn.execute(
            "SELECT COUNT(*) FROM memories WHERE substr(timestamp,1,10)=?",
            (today,)).fetchone()[0]
        row = conn.execute(
            "SELECT content, timestamp FROM memories ORDER BY id DESC LIMIT 1"
        ).fetchone()
        last = {"content": (row[0] or "")[:80], "timestamp": row[1]} if row else None
        tomb_total, tomb_recent = 0, []
        try:
            tomb_total = conn.execute(
                "SELECT COUNT(*) FROM memory_tombstones").fetchone()[0]
            cols = [r[1] for r in conn.execute(
                "PRAGMA table_info(memory_tombstones)").fetchall()]
            sel = ["memory_id", "category", "content"]
            if "deleted_at" in cols:
                sel.append("deleted_at")
            order = "deleted_at DESC" if "deleted_at" in cols else "rowid DESC"
            for r in conn.execute("SELECT %s FROM memory_tombstones ORDER BY %s"
                                  " LIMIT 5" % (", ".join(sel), order)).fetchall():
                item = {"id": r[0], "category": r[1], "content": (r[2] or "")[:60]}
                if len(r) > 3:
                    item["time"] = r[3]
                tomb_recent.append(item)
        except Exception:
            pass
    finally:
        conn.close()
    return {"total": total, "today_new": today_new, "last": last,
            "tomb_total": tomb_total, "tomb_recent": tomb_recent}


def _mem_overview_events(events_path, limit_lines=2000):
    """从 agent_events.jsonl 末尾读记忆类事件，分「召回」与「遗忘审计」两组。"""
    import json as _json
    recalls, forgets = [], []
    if not os.path.exists(events_path):
        raise FileNotFoundError(events_path)
    with open(events_path, "r", encoding="utf-8", errors="replace") as f:
        tail = collections.deque(f, maxlen=limit_lines)
    for line in tail:
        line = line.strip()
        if not line:
            continue
        try:
            ev = _json.loads(line)
        except Exception:
            continue
        if (ev.get("category") or "") != "memory":
            continue
        action = (ev.get("action") or "")
        ts = ev.get("timestamp") or ev.get("ts") or ""
        if action == "inject_with_links":
            det = ev.get("details") or {}
            mids = det.get("main_ids") or []
            nb = det.get("neighbor_ids") or []
            recalls.append({"time": ts, "result": ev.get("result") or "",
                            "main": len(mids), "neighbor": len(nb)})
        else:
            forgets.append({"time": ts, "action": action,
                            "result": ev.get("result") or "",
                            "detail": str((ev.get("details") or {}).get("detail") or
                                          ev.get("details") or "")[:80]})
    return {"recall_total_today": sum(
                1 for r in recalls if str(r["time"])[:10] == time.strftime("%Y-%m-%d")),
            "recall_recent": recalls[-5:][::-1],
            "forget_recent": forgets[-5:][::-1],
            "reject_count_today": sum(
                1 for x in forgets
                if str(x["time"])[:10] == time.strftime("%Y-%m-%d")
                and str(x["action"]).startswith("reject"))}


def _mem_overview_health(url="http://127.0.0.1:9077/health", timeout=1.5):
    """Hindsight 健康灯（只读 GET，失败即抛，由调用方降级）。"""
    import json as _json
    import urllib.request as _req
    with _req.urlopen(url, timeout=timeout) as r:
        d = _json.loads(r.read().decode("utf-8", "replace"))
    return {"status": d.get("status"), "database": d.get("database")}


def memory_overview_data(db_path=None, events_path=None, pending_fn=None,
                         health_fn=None):
    """四块数据汇总（纯函数式：路径/取数函数可注入，测试零碰真实库）。

    每块独立成败：失败块返回 {"ok": False, "error": "..."}——
    前端据此显示「暂时取不到」，**绝不用 0 冒充正常**。
    """
    from agent_state.state_manager import state_manager as _sm
    db_path = db_path or getattr(_sm, "memory_db", None)
    events_path = events_path or os.path.join(AGENT_STATE_DIR, "agent_events.jsonl")

    def _safe(fn, *a, **k):
        try:
            return {"ok": True, "data": fn(*a, **k)}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    home = _safe(_mem_overview_db, db_path)
    ev = _safe(_mem_overview_events, events_path)
    if pending_fn is None:
        def pending_fn():
            from agent_state.memory_forget import pending_mid
            return pending_mid()
    pend = _safe(lambda: {"mid": pending_fn()})
    health = _safe(health_fn or _mem_overview_health)
    return {"home": home, "events": ev, "pending": pend, "health": health,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.route("/api/memory/overview")
@_relay_forbidden
def api_memory_overview():
    """记忆管理面板只读汇总（四块）。零写入，不改底层写逻辑。"""
    try:
        data = memory_overview_data()
    except Exception as e:
        return jsonify({"code": 500, "error": f"记忆汇总失败: {e}"}), 500
    return jsonify({"code": 200, "data": data})



# ==================== 多端状态漫游（#371，M4 冻结=只读形态） ====================
# 瘦客户端（手机/平板）经 API 读取主机侧「状态快照」：近期历史摘要+界面偏好+
# 记忆统计。creator 门禁（漫游数据=私有状态聚合）。M4 双端互写仍冻结，
# 本端点只读、零写路径。

@app.route("/api/roaming/state", methods=["GET"])
def api_roaming_state():
    """瘦端状态漫游聚合（#371 一期）：{history_summary, ui_pref, memory_stats}。

    - history_summary：最近 5 条历史预览（content 截 60 字）——全文走
      /api/history 既有端点；
    - ui_pref：界面偏好只读透出（设备偏好语义跟设备走，瘦端自行决定采纳）；
    - memory_stats：长期记忆条数+分类分布（隐私内容不出，只出统计）。"""
    try:
        from agent_state import identity_manager as _idm
        _ident = _idm.current_identity()
        _is_creator = _idm.is_creator(_ident)
    except Exception:
        _is_creator = False
    if not _is_creator:
        return jsonify({"code": 403,
                        "error": "状态漫游需要 LV4 造物主设备——"
                                 "请在电脑端控制台操作"}), 403
    out = {"history_summary": [], "ui_pref": {}, "memory_stats": {}}
    try:
        hist = _read_console_history()
        out["history_summary"] = [
            {"role": m.get("role"), "ts": m.get("ts"),
             "preview": str(m.get("content", ""))[:60]}
            for m in hist[-5:]]
    except Exception:
        pass
    try:
        import json as _json
        pref_path = os.path.join(AGENT_STATE_DIR, "ui_pref.json")
        if os.path.isfile(pref_path):
            with open(pref_path, "r", encoding="utf-8") as f:
                out["ui_pref"] = _json.load(f)
    except Exception:
        pass
    try:
        from agent_state.state_manager import state_manager
        import sqlite3 as _sq
        conn = _sq.connect(state_manager.memory_db, timeout=3.0)
        total = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        by_cat = conn.execute(
            "SELECT category, COUNT(*) FROM memories"
            " GROUP BY category ORDER BY COUNT(*) DESC LIMIT 5").fetchall()
        conn.close()
        out["memory_stats"] = {"total": total,
                               "by_category": {k: v for k, v in by_cat}}
    except Exception:
        pass
    return jsonify({"code": 200, "data": out})


# ==================== 批174 · 今日履职（一屏感知，主线一） ====================
# 数据源全部为既有组件的只读投影，不新增底层机制：
#   ① HITL 熔断 / 租约派发 → _dev/agent_events.jsonl（hitl_token/lease_manager
#      的 _log_event 统一 sink，只取当天日期行）；
#   ② 隐私察觉（S2 脱敏结论，无窗口名——批135 红线）/ 主动关怀 → proactive.db
#      （proactive_log 当天 decision + sense_notes）。
# 异常一律降级为空段，绝不阻塞页面。


def _duty_items_from_events(lines, today):
    """agent_events.jsonl 当天行 → 人话履职条目（纯函数，测试锚用）。

    只挑「老板能感知」的事件：HITL 熔断确认、租约认领/派发裁决。
    其余（bug_fix/decision 等开发自用类）不进履职屏。"""
    import json as _json
    items = []
    mem_rows = []   # 记忆审计单独聚合：一轮回答写一条，逐条上屏会淹掉面板
    for raw in lines:
        try:
            ev = _json.loads(raw)
        except (ValueError, TypeError):
            continue
        ts = str(ev.get("timestamp") or "")
        if not ts.startswith(today):
            continue
        cat = str(ev.get("category") or "")
        action = str(ev.get("action") or "")
        result = str(ev.get("result") or "")
        if cat == "hitl":
            text = ("熔断确认：高危操作经你批准才执行" if result.startswith(
                ("ok", "pass", "confirm")) else "熔断票据被拒（fail-closed）")
            items.append({"ts": ts, "kind": "hitl", "text": text})
        elif cat == "lease":
            name = {"claim_granted": "跨端任务认领通过",
                    "claim_rejected": "越权认领被拦下",
                    "dispatch_rejected": "高危派发被熔断拦下",
                    "renew_granted": "任务续期通过",
                    "renew_rejected": "过期续期被拦下",
                    "released": "任务归还"}.get(action)
            if name:
                items.append({"ts": ts, "kind": "lease", "text": name})
        elif cat == "memory" and action == "inject_with_links":
            # 批187/C4：记忆注入审计。一天聚合成一行，明细留在事件行里可查。
            d = ev.get("details") or {}
            try:
                mem_rows.append((ts,
                                 len([i for i in (d.get("main_ids") or []) if i]),
                                 len([i for i in (d.get("neighbor_ids")
                                                  or []) if i])))
            except (TypeError, AttributeError):
                mem_rows.append((ts, 0, 0))
    if mem_rows:
        mem_rows.sort(key=lambda r: r[0])
        last_ts = mem_rows[-1][0]
        n_calls = len(mem_rows)
        n_main = sum(r[1] for r in mem_rows)
        n_nb = sum(r[2] for r in mem_rows)
        items.append({"ts": last_ts, "kind": "memory",
                      "text": ("翻出记忆 %d 次（共 %d 条，其中关联 %d 条；"
                               "最近一次 %s）" % (n_calls, n_main, n_nb,
                                               last_ts[11:16] or last_ts))})
    items.sort(key=lambda x: x["ts"])
    return items


def _duty_summary(items, proactive_block):
    """人话汇总（纯函数）：结论一句话 + 分类计数。"""
    counts = {"hitl": 0, "lease": 0, "privacy": 0, "care": 0}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    counts["privacy"] = int(proactive_block.get("sense_count") or 0)
    counts["care"] = int(proactive_block.get("fire_count") or 0)
    parts = []
    if counts["hitl"]:
        parts.append(f"替你把关了 {counts['hitl']} 次高危操作")
    if counts["lease"]:
        parts.append(f"处理了 {counts['lease']} 笔跨端任务")
    if counts["privacy"]:
        parts.append(f"察觉并避让了 {counts['privacy']} 次不该看的画面")
    if counts["care"]:
        parts.append(f"主动关怀了你 {counts['care']} 次")
    if counts.get("memory"):
        parts.append(f"翻出记忆 {counts['memory']} 次")
    summary = "今天小橘：" + ("；".join(parts) if parts else "安静待命，没打扰你。")
    return {"counts": counts, "summary": summary}


def _duty_event_paths():
    """履职事件库候选路径（绝对路径，不依赖当前工作目录）。

    2026-11-24 实抓根因：旧代码读相对路径 "_dev/agent_events.jsonl"，
    生产里那份停在 11-12 只有 453 字节，真正在写的是 agent_state 那份
    （exit_trace 走 AGENT_STATE_DIR）——于是「今日履职」明细永远空。
    两处都读：agent_state（exit_trace）+ _dev（hitl_token/ntfy_push）。
    """
    cand = []
    try:
        from xiaoju3 import AGENT_STATE_DIR
        cand.append(os.path.join(AGENT_STATE_DIR, "agent_events.jsonl"))
    except Exception:
        pass
    try:
        import paths
        cand.append(os.path.join(paths.DATA_ROOT, "_dev", "agent_events.jsonl"))
    except Exception:
        pass
    cand.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "agent_state", "agent_events.jsonl"))
    seen, uniq = set(), []
    for p in cand:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


@app.route("/api/duty/today")
def api_duty_today():
    """今日履职一屏感知（批174 主线一）：现有数据的人话聚合，零新机制。"""
    today = datetime.now().strftime("%Y-%m-%d")
    items = []
    try:
        rows = []
        for p in _duty_event_paths():
            if not os.path.exists(p):
                continue
            with open(p, encoding="utf-8", errors="ignore") as f:
                rows.extend(f.read().splitlines()[-2000:])   # 只看尾部，防大文件
        if rows:
            items = _duty_items_from_events(rows, today)
    except Exception:
        items = []
    pro = {"sense_count": 0, "fire_count": 0, "sense_notes": [], "log": []}
    try:
        import proactive
        proactive._connect().close()
        con = sqlite3.connect(proactive._db_path(), timeout=3.0)
        pro["fire_count"] = proactive._today_fire_count(con, today)
        notes = proactive.get_sense_notes(limit=10)
        pro["sense_notes"] = notes
        pro["sense_count"] = len(notes)
        pro["log"] = [{"ts": r[0], "decision": r[1], "reason": r[2]}
                      for r in con.execute(
                          "SELECT ts, action, decision, reason FROM"
                          " proactive_log WHERE ts LIKE ?"
                          " AND action <> 'sense_note' ORDER BY id"
                          " DESC LIMIT 50", (today + "%",)).fetchall()]
        # 察觉结论的落盘副本：内存里的 sense_notes 一重启就没了（2026-11-25
        # 装机实测：装前 privacy=9，重启后全变 0，首屏当天证据凭空消失）。
        # 所以同时也从 proactive_log 的 action='sense_note' 行里取。
        pro["sense_db"] = [{"ts": r[0], "note": r[1]}
                           for r in con.execute(
                               "SELECT ts, reason FROM proactive_log"
                               " WHERE ts LIKE ? AND action = 'sense_note'"
                               " ORDER BY id DESC LIMIT 20",
                               (today + "%",)).fetchall()]
        con.close()
    except Exception:
        pass   # proactive 缺席/关引擎 → 空段降级
    # 「察觉」也进明细：没有 HITL/租约的日子，首屏明细会是空的，老板就看不出
    # 今天干了什么。批135 红线不放宽——note 本身就是脱敏结论（不带窗口名/进程名）。
    # 内存与库两路合并去重，重启后仍能看到当天已发生的察觉。
    try:
        seen_note = set()
        merged = []
        for note in list(pro.get("sense_notes") or []) + list(pro.get("sense_db") or []):
            if not isinstance(note, dict):
                continue
            text = str(note.get("note") or "").strip()
            # 2026-11-26 修：proactive.get_sense_notes() 取的是「最近 N 条」，
            # 不按日期过滤；而 sense_db 那一路是按 today 过滤的。两路混进来后
            # 「今日履职」会把昨天深夜的察觉算成今天（实抓：date=2026-11-26，
            # items 里却是 2026-11-25T23:41 的察觉）。这里补上同口径日期过滤，
            # 只把今天的察觉算进今天的首屏；没有 ts 的旧数据无依据判断，保留。
            ts = str(note.get("ts") or "")
            if ts and not ts.startswith(today):
                continue
            if not text or text in seen_note:
                continue
            seen_note.add(text)
            merged.append({"ts": ts, "kind": "privacy",
                           "text": "察觉并避让：" + text})
        if merged:
            pro["sense_count"] = max(int(pro.get("sense_count") or 0), len(merged))
            items.extend(merged)
            items.sort(key=lambda x: str(x.get("ts") or ""))
    except Exception:
        pass
    data = _duty_summary(items, pro)
    data.update({"date": today, "items": items, "proactive": pro})
    return jsonify({"code": 200, "data": data})


# ==================== 阶段二 · 界面可见性补齐（只读接口） ====================
# 作息画像 / 记忆回传对账两张卡的数据面。红线：两个接口只读，
# 界面上不许触发任何同步写入；无画像/台账缺失 → ok:false + 人话 reason，不 500。


def _rhythm_payload(profile, hour):
    """作息画像 → 前端卡数据（纯函数，测试锚用）。"""
    import rhythm_learn as _rl
    allow, why = _rl.should_interrupt(profile, hour=hour)
    base = {
        "ok": bool(profile and profile.get("ok")),
        "days": int((profile or {}).get("days") or 0),
        "per_day": (profile or {}).get("per_day") or [0] * 24,
        "quiet_hours": (profile or {}).get("quiet_hours") or [],
        "active_hours": (profile or {}).get("active_hours") or [],
        "reason": (profile or {}).get("reason") or "还没学到你的作息（数据不足 3 天），先不打扰你",
        "now": {"allow": allow, "reason": why},
    }
    return base


def _memory_sync_payload(last_line, source_total, target_total,
                         backup=None, now_ts=None):
    """回传台账末行 + 两库条数 → 前端卡数据（纯函数，测试锚用）。

    A3「备份健康一屏」（2026-11-22）在原有字段上补一块 health：
    应写/实写/差集 + 上次距今多少小时 + 超 24 小时判黄 + 本地备份包时间。
    老字段（ok/last/source_total/target_total/reason）一个不动，向后兼容。
    """
    import json as _json
    if not last_line:
        return {"ok": False, "last": None, "source_total": source_total,
                "target_total": target_total,
                "health": _sync_health(None, source_total, target_total,
                                       backup, now_ts),
                "reason": "还没有回传记录（台账不存在），记忆尚未备份到总库"}
    try:
        last = _json.loads(last_line)
    except (ValueError, TypeError):
        return {"ok": False, "last": None, "source_total": source_total,
                "target_total": target_total,
                "health": _sync_health(None, source_total, target_total,
                                       backup, now_ts),
                "reason": "回传台账末行损坏（不是合法 JSON），请白天找包工头修复"}
    keep = {k: last.get(k) for k in
            ("ts", "source", "target", "written", "target_after")}
    return {"ok": True, "last": keep, "source_total": source_total,
            "target_total": target_total,
            "health": _sync_health(last, source_total, target_total,
                                   backup, now_ts),
            "reason": ""}


# 备份健康阈值（小时）：超过这个时间没成功备份一次，卡片转黄（老板口径：
# 「最近一次同步超 24 小时变黄」）。
BACKUP_STALE_HOURS = 24.0


def _sync_health(last, source_total, target_total, backup=None, now_ts=None):
    """备份健康块（纯函数）：算年龄/应写/实写/差集/是否超期/本地包。

    - 应写 = 本机库条数（拿不到就用台账记的 source_total）
    - 实写 = 总库条数（拿不到就用台账记的 target_after / target_before）
    - 差集 = 应写 - 实写（>0=总库还差几条，<0=总库比本机多）
    - age_hours 只按台账 ts 算；超 BACKUP_STALE_HOURS 判 stale（前端转黄）
    """
    import datetime as _dt
    import time as _time
    now = now_ts if now_ts is not None else _time.time()
    last = last if isinstance(last, dict) else {}

    def _pick(*vals):
        for v in vals:
            if v is None:
                continue
            try:
                return int(v)
            except (TypeError, ValueError):
                continue
        return None

    expected = _pick(source_total, last.get("source_total"))
    written = _pick(target_total, last.get("target_after"),
                    last.get("target_before"))
    diff = None
    if expected is not None and written is not None:
        diff = expected - written

    age_hours = None
    ts_raw = str(last.get("ts") or "").strip()
    if ts_raw:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                dt = _dt.datetime.strptime(ts_raw[:len(
                    _dt.datetime.now().strftime(fmt))], fmt)
                age_hours = max(0.0, round((now - dt.timestamp()) / 3600.0, 1))
                break
            except (ValueError, TypeError):
                continue

    stale = bool(age_hours is not None and age_hours > BACKUP_STALE_HOURS)
    if not ts_raw:
        status = "unknown"
    elif stale:
        status = "warn"
    else:
        status = "ok"
    return {"status": status, "stale": stale, "age_hours": age_hours,
            "expected": expected, "written": written, "diff": diff,
            "stale_hours": BACKUP_STALE_HOURS, "backup": backup}


def _latest_local_backup(base_dir=None):
    """本地备份包里最新的一个（只读扫描，失败返回 None）。

    候选顺序：显式 base_dir → xiaoju3.PROJECT_ROOT/backups（冻结包里
    PROJECT_ROOT 才是程序根）→ 本文件同级 backups。生产实抓过一次教训：
    冻结后 __file__ 指向 _internal，只看它永远扫不到 F:\\XUNandxiaoju3\\backups。
    """
    import glob as _glob
    import time as _time
    roots = []
    if base_dir:
        roots.append(base_dir)      # 显式指定=只看这一处，不偷偷回退
    else:
        try:
            import xiaoju3 as _xj
            roots.append(os.path.join(str(_xj.PROJECT_ROOT), "backups"))
        except Exception:
            pass
        roots.append(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "backups"))
    for root in roots:
        try:
            files = [p for p in _glob.glob(os.path.join(root, "*"))
                     if os.path.isfile(p) and p.lower().endswith(
                         (".zip", ".gz", ".tar"))]
            if not files:
                continue
            newest = max(files, key=os.path.getmtime)
            mtime = os.path.getmtime(newest)
            return {"name": os.path.basename(newest),
                    "ts": _time.strftime("%Y-%m-%dT%H:%M:%S",
                                         _time.localtime(mtime)),
                    "size": os.path.getsize(newest),
                    "age_hours": round(max(0.0, (_time.time() - mtime) / 3600.0),
                                       1)}
        except Exception:
            continue
    return None


def _hindsight_bank_total(base, bank):
    """Hindsight list 接口只读拉某库条数；失败返回 None（不抛）。

    注：本模块没有模块级 import json（历史原因），这里必须局部导入，
    否则 NameError 被 except 吞掉、条数恒为 None（2026-11-20 实抓修）。
    """
    try:
        import json as _json
        import urllib.request
        url = base.rstrip("/") + "/v1/default/banks/" + bank + \
            "/memories/list?limit=1"
        with urllib.request.urlopen(url, timeout=3.0) as r:
            j = _json.loads(r.read().decode("utf-8", "ignore"))
        return int(j.get("total") or 0)
    except Exception:
        return None


@app.route("/api/rhythm/profile")
def api_rhythm_profile():
    """作息画像只读卡：学了什么 + 此刻该不该打扰你。零写入。"""
    try:
        import rhythm_learn
        profile = rhythm_learn.load_profile()
    except Exception:
        profile = None
    hour = datetime.now().hour
    return jsonify({"code": 200,
                    "data": _rhythm_payload(profile, hour)})


@app.route("/api/memory/sync/status")
def api_memory_sync_status():
    """记忆回传对账只读卡：台账末行 + 分库/总库条数。零写入。"""
    ledger = os.path.join("_ops", "memory_sync_ledger.jsonl")
    last_line = None
    try:
        if os.path.exists(ledger):
            with open(ledger, encoding="utf-8", errors="ignore") as f:
                lines = [ln for ln in f.read().splitlines() if ln.strip()]
            last_line = lines[-1] if lines else None
    except Exception:
        last_line = None
    last = None
    try:
        import json as _json
        last = _json.loads(last_line) if last_line else None
    except (ValueError, TypeError):
        last = None
    src_total = tgt_total = None
    if isinstance(last, dict) and last.get("base") and last.get("target"):
        src_total = _hindsight_bank_total(last["base"], str(
            last.get("source") or "xiaoju3-project"))
        tgt_total = _hindsight_bank_total(last["base"], str(last["target"]))
    data = _memory_sync_payload(last_line, src_total, tgt_total,
                                backup=_latest_local_backup())
    # 兜底：Hindsight 拉不到实时条数时，用台账自己记下的历史数字，
    # 免得卡片显示「0 条」误导老板（2026-11-20 修）。
    if isinstance(last, dict):
        if data.get("source_total") is None and last.get("source_total") is not None:
            try:
                data["source_total"] = int(last["source_total"])
            except (TypeError, ValueError):
                pass
        if data.get("target_total") is None:
            fallback = last.get("target_after")
            if fallback is None:
                fallback = last.get("target_before")
            try:
                if fallback is not None:
                    data["target_total"] = int(fallback)
            except (TypeError, ValueError):
                pass
    return jsonify({"code": 200, "data": data})


@app.route("/api/events")
def api_events():
    """页面级 UI 事件 SSE 长连接（#348 三期推模式）：后台任务（插件转写等）
    完成时经 ui_events.publish 广播，前端 EventSource 实时渲染新气泡。

    与请求级 /api/chat/stream 正交（独立连接独立生命周期，零冲突）；
    15s 无事件发 SSE 注释行心跳防代理/浏览器超时断连；断开 finally 注销。

    [R1-5 SSE 跨租户隔离，M5.5-P0b，2026-11-10] 订阅前判 creator：
    造物主收全量广播；访客只收「自发起事件」（publish 时带 origin 身份
    且等于本连接访客 ID 的事件，如访客自己的任务完成通知）——拍板/
    HITL 卡/中继审批等 creator 域事件对访客物理不可见（空转+心跳，
    连接不断防前端重连风暴）。判据走 identity_manager 唯一判据。"""
    import queue as _queue
    import ui_events
    import json as _json
    import time as _time

    from agent_state import identity_manager as _idm
    try:
        _ident = _idm.current_identity()
        _is_creator = _idm.is_creator(_ident)
    except Exception:
        # 身份链异常=宁可空转不泄漏（fail-closed：按访客隔离处理）
        _ident = None
        _is_creator = False
    _guest_origin = "" if _is_creator else (_ident or "")

    def _allowed(ev):
        """访客过滤器：creator 域事件（无 origin 或 origin≠本访客）丢弃。"""
        if _is_creator:
            return True
        origin = str(ev.get("origin") or "")
        # 无 origin 标记的事件=系统/creator 域广播（拍板/HITL/中继审批/
        # 转写完成等），访客一律不可见；带 origin 且等于本访客 ID 的
        # 自发起事件放行。
        return bool(origin) and origin == _guest_origin

    def generate():
        q = ui_events.subscribe()
        deadline = _time.time() + 1800   # 30 分钟上限：防极端泄漏（前端 EventSource 原生重连续上）
        try:
            yield ": connected\n\n"   # SSE 注释行：连接建立确认
            while _time.time() < deadline:
                try:
                    ev = q.get(timeout=15)
                    if not _allowed(ev):
                        continue   # 访客越权事件静默丢弃（连接保持，不惊动前端）
                    yield "event: {}\n".format(ev.get("type", "ui"))
                    yield "data: {}\n\n".format(
                        _json.dumps(ev, ensure_ascii=False))
                except _queue.Empty:
                    yield ": ping\n\n"   # 心跳（15s）
        finally:
            ui_events.unsubscribe(q)

    from flask import Response
    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


# ==================== 语音输入（2026-10-25 UI 二期：录音状态机+本地转写） ====================
# 方案选型（队长"最稳"要求）：Python sounddevice 后端录音（_deps 依赖自足），
# 非 MediaRecorder——WebView2 getUserMedia 需权限事件代理而 pywebview 不处理，
# 高风险弃用。faster-whisper 复用 video_ingest 的 _deps 底座（16kHz int16 采集
# 直转 np.float32 数组，免临时文件）。状态机单例（start/stop 两段式）。
# 2026-10-26 简化定稿（队长拍板）：废弃多设备枚举花活——device=None 系统默认
# 设备一发开流；samplerate=None=设备自身默认率（sounddevice 内建回退，WASAPI
# 不吃 16k 直采的 -9997 教训收编为缺省语义），stop 时统一重采样 16k；流释放
# 收口 _stt_close_stream()（start 半途失败/stop 任何路径都必达 close，防流
# 泄漏占设备）；sounddevice 打不开→pyaudio 兜底引擎（阻塞读线程模拟回调；
# py3.14 无官方 wheel，缺席时报人话错误不装死）。
_STT = {"recording": False, "stream": None, "frames": [], "error": ""}
_STT_OPENCC = None   # opencc t2s 转换器（懒加载进程内复用）

# 转写引导词（2026-10-26 队长真机反馈双修：whisper 短指令易出繁体+同音字错
#（"帮我记个待办"实锤转成"幫我機個帶班"）——①强制简体声明 ②高频指令词汇
# 表引导（把小橘的常用指令词喂给解码器提准）
_STT_PROMPT = ("以下是普通话的句子，请使用简体中文输出。"
               "小橘，帮我记个待办，添加日程，总结视频，系统自检。")


def _stt_deps_path():
    """_deps 绝对路径（video_ingest 同源——依赖自足模式复用）。"""
    import os as _os
    return _os.path.join(main.AGENT_STATE_DIR, "plugins", "_deps")


def _stt_close_stream():
    """无条件释放当前录音流（close 必达——泄漏流占死设备=后续 -9999 温床）。
    两步各自吞异常：哪怕 stop 炸了 close 也要走到。"""
    stream = _STT.get("stream")
    _STT["stream"] = None
    if stream is None:
        return
    for step in ("stop", "close"):
        try:
            getattr(stream, step)()
        except Exception:
            pass


def _stt_open_pyaudio(frames_ref, rate_box):
    """pyaudio 兜底引擎（sounddevice 打不开才走）：默认输入设备阻塞开流+
    后台读线程模拟回调形态，返回带 stop()/close() 口的包装流（与
    sounddevice InputStream 同构，释放路径零分支）。
    py3.14 无官方 wheel（源码构建需 PortAudio 头文件，2026-10-26 实测失败）
    ——缺席时人话报错，不静默假装可用。"""
    try:
        import pyaudio
    except ImportError:
        raise RuntimeError(
            "sounddevice 打不开，且 pyaudio 兜底未安装（Python 3.14 暂无官方 "
            "wheel）——请检查系统麦克风隐私设置后重试")
    import threading as _th
    import numpy as _np
    pa = pyaudio.PyAudio()
    try:
        info = pa.get_default_input_device_info()
        rate = int(info["defaultSampleRate"])
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=rate,
                         input=True, frames_per_buffer=1024)
    except Exception:
        pa.terminate()
        raise
    stop_evt = _th.Event()

    def _reader():
        while not stop_evt.is_set():
            try:
                data = stream.read(1024, exception_on_overflow=False)
            except Exception:
                break
            frames_ref.append(
                _np.frombuffer(data, dtype=_np.int16).reshape(-1, 1))

    th = _th.Thread(target=_reader, daemon=True)
    th.start()
    rate_box["rate"] = rate

    class _PyAudioStream:
        def stop(self):
            stop_evt.set()
            th.join(timeout=2.0)

        def close(self):
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
            pa.terminate()
    return _PyAudioStream()


def _stt_whisper():
    """faster-whisper 模型（懒加载+进程内复用；_deps 在 sys.path 由本函数保证）。
    档位 small（2026-10-26 队长拍板 base→small 识别率质变，int8 CPU；内存不够
    时 env XIAOJU3_STT_MODEL 可降回 base——env 可调不硬编码）。"""
    import sys as _sys
    deps = _stt_deps_path()
    if deps not in _sys.path:
        _sys.path.insert(0, deps)
    import os as _os
    _os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    _os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    from faster_whisper import WhisperModel
    global _STT_MODEL
    try:
        return _STT_MODEL
    except NameError:
        name = _os.environ.get("XIAOJU3_STT_MODEL", "small")
        try:
            _STT_MODEL = WhisperModel(name, device="cpu", compute_type="int8",
                                      download_root=_os.path.join(deps, "_models"))
        except Exception:
            # 镜像超时不炸本地（2026-10-26 hf-mirror 挂时 eval 实锤：缓存齐全
            # 仍 LocalEntryNotFoundError）——回落纯本地缓存加载
            _STT_MODEL = WhisperModel(name, device="cpu", compute_type="int8",
                                      download_root=_os.path.join(deps, "_models"),
                                      local_files_only=True)
        return _STT_MODEL


def _stt_t2s(text):
    """繁→简兜底（opencc t2s，2026-10-26 队长拍板）：initial_prompt 拦不住的
    顽固繁体在此保证简体出口。opencc 缺席→原文返回不报错（依赖缺席降级，
    不 500 不装死）。"""
    if not text:
        return text
    global _STT_OPENCC
    try:
        if _STT_OPENCC is None:
            import sys as _sys
            deps = _stt_deps_path()
            if deps not in _sys.path:
                _sys.path.insert(0, deps)
            from opencc import OpenCC
            _STT_OPENCC = OpenCC("t2s")
        return _STT_OPENCC.convert(text)
    except Exception:
        return text


@app.route("/api/stt/start", methods=["POST"])
@_relay_forbidden
def api_stt_start():
    """开始录音（系统默认输入设备；sounddevice InputStream 后台回调采集，
    pyaudio 兜底）。幂等语义（2026-10-26 生产实锤：webview 响应迟滞时前端
    连点重发，409 会让前端状态彻底脱同步）——已在录音中返回 200+note。"""
    if _STT["recording"]:
        return jsonify({"code": 200, "data": {"ok": True, "note": "已在录音中"}})
    try:
        import sys as _sys
        deps = _stt_deps_path()
        if deps not in _sys.path:
            _sys.path.insert(0, deps)
        import sounddevice as sd
        _STT["frames"] = []
        _STT["error"] = ""
        _STT["engine"] = ""

        def _cb(indata, frames, time_info, status):
            _STT["frames"].append(indata.copy())

        # 防泄漏守卫：上一条流若因异常残留未释放，开新流前先收口
        _stt_close_stream()
        try:
            stream = sd.InputStream(samplerate=None, channels=1,
                                    dtype="int16", device=None, callback=_cb)
            try:
                stream.start()
            except Exception:
                try:
                    stream.close()
                except Exception:
                    pass
                raise
            _STT["engine"] = "sounddevice"
        except Exception:
            stream = _stt_open_pyaudio(_STT["frames"], _STT)
            _STT["engine"] = "pyaudio"
        _STT["stream"] = stream
        _STT["samplerate"] = int(getattr(stream, "samplerate", 0)
                                 or _STT.get("rate") or 16000)
    except Exception as e:
        _stt_close_stream()   # 开流半途失败也绝不留半开流
        _STT["recording"] = False
        return jsonify({"code": 503, "error": f"录音启动失败: {e}"}), 503
    _STT["recording"] = True
    return jsonify({"code": 200, "data": {"ok": True, "engine": _STT["engine"]}})


@app.route("/api/stt/stop", methods=["POST"])
@_relay_forbidden
def api_stt_stop():
    """停止录音+本地转写：frames→np.float32/32768→Whisper（语言中文优先）
    →文字。空音频/静音 → 空串文案（不报错——用户可能误触）。
    流释放两道保险：先收口（转写前归还设备，不让慢模型占着麦），外层
    finally 再兜一次（任何路径退出流必已释放）。"""
    if not _STT["recording"]:
        return jsonify({"code": 409, "error": "没有进行中的录音"})
    _STT["recording"] = False
    try:
        _stt_close_stream()
        frames = _STT["frames"]
        _STT["frames"] = []
        try:
            import numpy as np
            audio = np.concatenate(frames, axis=0).flatten().astype(np.float32) / 32768.0
            sr = _STT.get("samplerate") or 16000
            if sr != 16000:   # 按设备默认率采集——统一重采样到 Whisper 16kHz
                n_out = int(len(audio) * 16000 / sr)
                audio = np.interp(
                    np.linspace(0, len(audio) - 1, n_out),
                    np.arange(len(audio)), audio).astype(np.float32)
        except Exception as e:
            return jsonify({"code": 200, "data": {"text": "", "note": f"无音频数据: {e}"}})
        if audio.size < 1600:   # <0.1s 视为误触
            return jsonify({"code": 200, "data": {"text": "", "note": "录音太短"}})
        # 静音门（2026-10-26 生产实锤：近静音喂 whisper 会复读 initial_prompt
        # 尾巴）——RMS 阈值 0.005→0.003（队长口径：误吃说话宁可放宽）；响度
        # 插桩进日志（dashboard_live log）供后续调阈值
        rms = float(np.sqrt(np.mean(audio ** 2)))
        print(f"[stt] stop: engine={_STT.get('engine')} sr={sr} "
              f"dur={len(audio)/16000:.1f}s rms={rms:.4f}", flush=True)
        if rms < 0.003:
            return jsonify({"code": 200,
                            "data": {"text": "", "note": "环境太安静，没听清"}})
        model = _stt_whisper()
        segments, info = model.transcribe(audio, language="zh", beam_size=1,
                                          initial_prompt=_STT_PROMPT)
        text = _stt_t2s(
            "".join(s.text.strip() for s in segments if s.text.strip()))
        # 引导词回声门（收窄版）：仅低响度带（rms<0.015，纯底噪区）才判回声
        # ——真说话响度远高于此，结构性不可能被吃（2026-10-26 教训：旧版
        # 全响度判回声，把"小橘帮我记个待办"这类⊆引导词的转写整句误杀）
        _strip = lambda s: re.sub(r"[，。？！、,.?!～~\s]", "", s)
        if (rms < 0.015 and len(_strip(text)) >= 4
                and _strip(text) in _strip(_STT_PROMPT)):
            print(f"[stt] echo-gate: quiet rms={rms:.4f} text={text[:40]}",
                  flush=True)
            return jsonify({"code": 200,
                            "data": {"text": "", "note": "只有杂音，没听清"}})
        print(f"[stt] stop ok: text_len={len(text)}", flush=True)
        return jsonify({"code": 200, "data": {"text": text}})
    finally:
        _stt_close_stream()   # 第二道保险：哪怕上面任何一步抛异常也已收口


@app.route("/api/attach_upload", methods=["POST"])
@_relay_forbidden
def api_attach_upload():
    """移动端附件上传（MA3，2026-10-31 队长指令：附件按钮接活）：
    手机浏览器 FormData 上传文件内容 → 落临时文件 → 复用 doc_ingest
    _extract_text 解析 → 挂 _doc_attach_store（随下一次对话消费）。
    与桌面 /api/doc_upload（JSON 绝对路径形态）互补——桌面链零改动。"""
    f = request.files.get("file")
    if f is None or not f.readable():
        return jsonify({"code": 400, "error": "缺 file 字段"}), 400
    name = os.path.basename(f.filename or "attachment")
    ext = os.path.splitext(name)[1].lower()
    allowed = (".txt", ".md", ".pdf", ".docx", ".xlsx",
               ".py", ".js", ".json")
    if ext not in allowed:
        return jsonify({"code": 400, "error": "仅支持文档（txt/md/pdf/docx/xlsx）"
                                             "与代码文件（py/js/json）"}), 400
    data = f.read()
    if len(data) > 20 * 1024 * 1024:
        return jsonify({"code": 400, "error": "文件超 20MB 上限"}), 400
    tmp_path = None
    try:
        import tempfile
        fd, tmp_path = tempfile.mkstemp(suffix=ext, prefix="xj3_mattach_")
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        import plugin_loader
        rec = plugin_loader.loaded_plugins().get("doc_ingest")
        extract = rec["module"]._extract_text if rec else None
        if extract is None:
            # 兜底直导（测试哨兵关插件时仍可用）：doc_ingest 实体在
            # agent_state/plugins/（仓库 plugins/ 为另一族），逐候选搜索
            import importlib as _il
            for _mn in ("agent_state.plugins.doc_ingest",
                        "plugins.doc_ingest", "doc_ingest"):
                try:
                    extract = getattr(_il.import_module(_mn),
                                      "_extract_text", None)
                except Exception:
                    extract = None
                if extract:
                    break
        if extract is None:
            return jsonify({"code": 503, "error": "doc_ingest 插件未装载"}), 503
        text = str(extract(tmp_path))
        if not text.strip():
            return jsonify({"code": 400, "error": "提取后没有可用文本（可能是扫描件图片 PDF）"}), 400
        mounted = _doc_attach_store([{"name": name, "text": text}])
        return jsonify({"code": 200, "data": {"name": name,
                                              "chars": len(text),
                                              "mounted": mounted}})
    except Exception as e:
        return jsonify({"code": 400, "error": f"附件解析失败: {e}"}), 400
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ---------------------------------------------------------------- 文件收件箱
# 阶段一（2026-12-01 队长令）：手机把文件传到电脑 D:\XJ3_收件箱，先打通通道。
# 本阶段只做「落盘 + 文件名净化 + realpath 越界校验 + 大小上限」；
# 后缀白名单 / SHA256 回执 / 绑定设备白名单 属阶段二，还没做（不粉饰）。
INBOX_DIRNAME = "XJ3_收件箱"


def _inbox_root():
    return os.environ.get("XIAOJU3_INBOX_DIR") or os.path.join("D:\\", INBOX_DIRNAME)


def _inbox_max_bytes():
    try:
        mb = int(os.environ.get("XIAOJU3_INBOX_MAX_MB", "200"))
    except ValueError:
        mb = 200
    return max(1, mb) * 1024 * 1024


def _inbox_unique_path(root, name):
    """把上传文件名压成纯文件名，落盘前用 realpath 校验绝不越出收件箱。"""
    base = os.path.basename((name or "file").replace("\\", "/")).strip()
    if not base or base in (".", ".."):
        base = "file"
    stem, ext = os.path.splitext(base)
    cand = os.path.join(root, base)
    n = 0
    while True:
        real = os.path.realpath(cand)
        if os.path.commonpath([root, real]) != root:
            raise ValueError("文件名非法（越出收件箱）")
        if not os.path.exists(real):
            return real
        n += 1
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        suffix = "" if n == 1 else "_%d" % n
        cand = os.path.join(root, "%s_%s%s%s" % (stem, stamp, suffix, ext))


# ---- 阶段二门禁（2026-12-05）：文件收发一律「已配对设备」才放行 ----
# 判据与全站鉴权门同源：回环=本机控制台；中继=已配对主设备且桥签已验
# （伪造/缺签在 before_request 已降级访客 → 这里 False）。fail-closed。
# 注：手机上「已配对」的凭据形态是桥签绑定的 identity + 绑路径签名，
# 不是另建一份 device_id/token 清单（本项目无持久设备清单，见共享记忆）。
FILE_RELAY_MAX_MB_DEFAULT = 50


def _relay_file_max_bytes():
    """中继回程单文件上限（中继进程扛不住 200MB 直传）。"""
    try:
        mb = int(os.environ.get("XIAOJU3_RELAY_FILE_MAX_MB",
                                str(FILE_RELAY_MAX_MB_DEFAULT)))
    except ValueError:
        mb = FILE_RELAY_MAX_MB_DEFAULT
    return max(1, mb) * 1024 * 1024


def _file_transfer_allowed():
    if getattr(g, "relay", False):
        return _relay_paired_creator()
    return request.remote_addr in ("127.0.0.1", "::1")


def _file_gate(fn):
    @functools.wraps(fn)
    def _guard(*args, **kwargs):
        if not _file_transfer_allowed():
            return jsonify({"code": 403,
                            "error": "该操作需要已配对的设备身份——请先完成手机"
                                     "配对，或在电脑端控制台操作"}), 403
        return fn(*args, **kwargs)
    return _guard


def _inbox_resolve(name):
    """把外部文件名解析成收件箱内的真实路径；越界/空名一律拒。"""
    root = os.path.realpath(_inbox_root())
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    if not base or base in (".", ".."):
        raise ValueError("缺文件名")
    real = os.path.realpath(os.path.join(root, base))
    if os.path.commonpath([root, real]) != root:
        raise ValueError("文件名非法（越出收件箱）")
    return root, real


def _sha256_of(path):
    import hashlib as _hl
    h = _hl.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@app.route("/api/file_drop", methods=["POST"])
@_relay_forbidden
@_file_gate
def api_file_drop():
    """手机传文件到电脑收件箱（阶段一）。返回落盘名、字节数、绝对路径。"""
    f = request.files.get("file")
    if f is None or not f.readable():
        return jsonify({"code": 400, "error": "缺 file 字段"}), 400
    limit = _inbox_max_bytes()
    data = f.read()
    if len(data) > limit:
        return jsonify({"code": 400,
                        "error": "文件超 %.0fMB 上限" % (limit / 1048576.0)}), 400
    try:
        root = os.path.realpath(_inbox_root())
        os.makedirs(root, exist_ok=True)
        saved = _inbox_unique_path(root, f.filename or "file")
        with open(saved, "wb") as fh:
            fh.write(data)
    except ValueError as e:
        return jsonify({"code": 400, "error": str(e)}), 400
    except OSError as e:
        return jsonify({"code": 500, "error": "落盘失败：%s" % e}), 500
    return jsonify({"code": 200, "data": {"name": os.path.basename(saved),
                                          "size": len(data),
                                          "saved_to": saved}})


@app.route("/api/inbox/list", methods=["GET"])
@_relay_forbidden
@_file_gate
def api_inbox_list():
    """收件箱最近文件（给控制台/手机看「刚传的到了」用）。"""
    root = os.path.realpath(_inbox_root())
    files = []
    try:
        for name in os.listdir(root):
            p = os.path.join(root, name)
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            files.append({"name": name, "size": st.st_size,
                          "mtime": datetime.fromtimestamp(st.st_mtime)
                          .strftime("%Y-%m-%d %H:%M:%S")})
    except FileNotFoundError:
        pass
    except OSError as e:
        return jsonify({"code": 500, "error": "读收件箱失败：%s" % e}), 500
    files.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify({"code": 200, "data": {"dir": root, "files": files[:20]}})


@app.route("/api/file_info", methods=["GET"])
@_relay_forbidden
@_file_gate
def api_file_info():
    """取回前先看：名字 / 大小 / SHA256 —— 手机下载后自己再算一次能对上。"""
    try:
        _root, real = _inbox_resolve(request.args.get("name"))
    except ValueError as e:
        return jsonify({"code": 400, "error": str(e)}), 400
    if not os.path.isfile(real):
        return jsonify({"code": 404, "error": "收件箱里没有这个文件"}), 404
    st = os.stat(real)
    return jsonify({"code": 200, "data": {
        "name": os.path.basename(real), "size": st.st_size,
        "sha256": _sha256_of(real),
        "mtime": datetime.fromtimestamp(st.st_mtime)
        .strftime("%Y-%m-%d %H:%M:%S")}})


@app.route("/api/file_get", methods=["GET"])
@_relay_forbidden
@_file_gate
def api_file_get():
    """手机从电脑收件箱取文件（阶段二·电脑→手机）。

    直传单次 GET，靠 conditional=True 支持 Range（断点续传/分块拉取都走它，
    不另造分片协议——分片协议自己要处理序、重传、重组，收益不抵风险）。
    中继回程超 50MB 直接拒并给人话，绝不静默失败。
    """
    try:
        root, real = _inbox_resolve(request.args.get("name"))
    except ValueError as e:
        return jsonify({"code": 400, "error": str(e)}), 400
    if not os.path.isfile(real):
        return jsonify({"code": 404, "error": "收件箱里没有这个文件"}), 404
    size = os.path.getsize(real)
    cap = _relay_file_max_bytes()
    if getattr(g, "relay", False) and size > cap:
        return jsonify({"code": 400,
                        "error": "这个文件 %dMB，走外网超过 %dMB 上限传不了——"
                                 "回家在局域网里传"
                                 % (int(size / 1048576.0 + 0.5),
                                    int(cap / 1048576.0))}), 400
    base = os.path.basename(real)
    return send_from_directory(root, base, as_attachment=True,
                               download_name=base, conditional=True)


def _set_system_clipboard(text):
    """把文本写进 Windows 系统剪贴板（ctypes 直写 CF_UNICODETEXT，不建 Tk；
    非 Windows 环境返回 False）。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.EmptyClipboard.restype = ctypes.c_bool
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        if not user32.OpenClipboard(None):
            return False
        try:
            user32.EmptyClipboard()
            data = str(text or "")
            h = kernel32.GlobalAlloc(GMEM_MOVEABLE, (len(data) + 1) * 2)
            if not h:
                return False
            p = kernel32.GlobalLock(h)
            if not p:
                kernel32.GlobalFree(h)
                return False
            try:
                buf = (ctypes.c_wchar * (len(data) + 1)).from_address(p)
                buf.value = data
            finally:
                kernel32.GlobalUnlock(h)
            if not user32.SetClipboardData(CF_UNICODETEXT, h):
                kernel32.GlobalFree(h)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


@app.route("/api/clipboard/set", methods=["POST"])
@_relay_forbidden
def api_clipboard_set():
    """手机把一段文字塞进电脑剪贴板（演示点：手机复制 → 电脑 Ctrl+V）。"""
    payload = request.get_json(silent=True) or {}
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return jsonify({"code": 400, "error": "缺 text 内容"}), 400
    if len(text) > 100000:
        return jsonify({"code": 400, "error": "文本过长（上限 10 万字符）"}), 400
    if not _set_system_clipboard(text):
        return jsonify({"code": 500, "error": "写电脑剪贴板失败（系统忙或无权限）"}), 500
    return jsonify({"code": 200, "data": {"chars": len(text)}})


@app.route("/api/push_to_phone", methods=["POST"])
def api_push_to_phone():
    """电脑把一段文字/链接推到手机（演示点：控制台点一下，手机弹出来）。
    走既有页面级事件总线 /api/events（SSE），手机端监听 phone_push。"""
    payload = request.get_json(silent=True) or {}
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return jsonify({"code": 400, "error": "缺 text 内容"}), 400
    text = text.strip()
    if len(text) > 20000:
        return jsonify({"code": 400, "error": "文本过长（上限 2 万字符）"}), 400
    import ui_events
    n = ui_events.publish("phone_push", text=text)
    return jsonify({"code": 200, "data": {"delivered": n, "chars": len(text)}})


@app.route("/api/route/status", methods=["GET"])
def api_route_status():
    """端云路由状态灯（演示点③）：云端可达 / 本地模型在跑 / 都不可用。
    纯只读：route_state.snapshot()，零写入。"""
    import route_state
    return jsonify({"code": 200, "data": route_state.snapshot()})


@app.route("/api/lease/status", methods=["GET"])
def api_lease_status():
    """拼桌子·第一批：控制台租约灰字的数据口（只读，零写入零加锁）。
    返回当前跨端任务租约快照：谁持有、几点到期、还剩多少秒。"""
    import time as _t
    from agent_state import lease_manager as _lease
    st = _lease.lease_status()
    now = int(_t.time())
    if not st:
        return jsonify({"code": 200,
                        "data": {"active": False,
                                 "text": "当前无跨端任务租约（任务自由派发）"}})
    remain = max(0, st["expires_at"] - now)
    text = "当前派活租约：%s（%d 分钟后到期）" % (st["holder"], max(0, remain // 60))
    return jsonify({"code": 200, "data": {"active": True, "holder": st["holder"],
                                          "expires_at": st["expires_at"],
                                          "remain_s": remain, "text": text}})


@app.route("/api/stt/transcribe", methods=["POST"])
@_relay_forbidden
def api_stt_transcribe():
    """移动端语音转写（MA2.1，2026-10-31 队长指令：语音按钮必须活）：
    手机浏览器 MediaRecorder 录音（webm/opus）→ 上传 → PyAV 解码 16k →
    与 /api/stt/stop 同门槛（静音门/echo 门）→ Whisper → 文字。
    与 stop 端点的门槛逻辑为**有意复制**（零接触桌面链=零回归风险），
    两处门槛如调整须同步（对照 mobile_sync_checklist 纪律）。"""
    try:
        import av as _av
        import io as _io
        import numpy as np
    except ImportError as e:
        return jsonify({"code": 503, "error": f"解码依赖缺席: {e}"}), 503
    f = request.files.get("audio")
    if f is None or not f.readable():
        return jsonify({"code": 400, "error": "缺 audio 文件字段"}), 400
    raw = f.read()
    if len(raw) < 1000:
        return jsonify({"code": 200, "data": {"text": "", "note": "录音太短"}})
    try:
        container = _av.open(_io.BytesIO(raw))
        resampler = _av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks = []
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                arr = rf.to_ndarray().flatten().astype(np.float32) / 32768.0
                chunks.append(arr)
        container.close()
        if not chunks:
            return jsonify({"code": 200, "data": {"text": "", "note": "无音频数据"}})
        audio = np.concatenate(chunks)
    except Exception as e:
        return jsonify({"code": 400, "error": f"音频解码失败: {e}"}), 400
    if audio.size < 1600:   # <0.1s 误触
        return jsonify({"code": 200, "data": {"text": "", "note": "录音太短"}})
    rms = float(np.sqrt(np.mean(audio ** 2)))
    print(f"[stt] transcribe: bytes={len(raw)} dur={len(audio)/16000:.1f}s "
          f"rms={rms:.4f}", flush=True)
    if rms < 0.003:
        return jsonify({"code": 200, "data": {"text": "", "note": "环境太安静，没听清"}})
    model = _stt_whisper()
    segments, info = model.transcribe(audio, language="zh", beam_size=1,
                                      initial_prompt=_STT_PROMPT)
    text = _stt_t2s(
        "".join(s.text.strip() for s in segments if s.text.strip()))
    _strip = lambda s: re.sub(r"[，。？！、,.?!～~\s]", "", s)
    if (rms < 0.015 and len(_strip(text)) >= 4
            and _strip(text) in _strip(_STT_PROMPT)):
        return jsonify({"code": 200,
                        "data": {"text": "", "note": "只有杂音，没听清"}})
    print(f"[stt] transcribe ok: text_len={len(text)}", flush=True)
    return jsonify({"code": 200, "data": {"text": text}})


@app.route("/api/pet_pref", methods=["GET"])
@_relay_forbidden
def api_pet_pref_get():
    """桌宠开关读取（2026-10-28 队长拍板默认关）：ui_pref.json 的
    desktop_pet_enabled 字段，缺席=False。前端启动据此决定是否注入
    desktop-pet.js（关=不渲染狐狸零开销）。只读，失败给默认关。"""
    import json as _json
    import os as _os
    import xiaoju3 as _x3
    enabled = False
    try:
        path = _os.path.join(_x3.AGENT_STATE_DIR, "ui_pref.json")
        with open(path, encoding="utf-8") as f:
            enabled = bool(_json.load(f).get("desktop_pet_enabled", False))
    except Exception:
        enabled = False
    return jsonify({"code": 200, "data": {"enabled": enabled}})


@app.route("/api/pet_pref", methods=["POST"])
@_relay_forbidden
def api_pet_pref_set():
    """桌宠开关写入：ui_pref.json 读改写（tmp+replace 原子落盘）。与桌面
    进程的 set_layout_pref 共享文件——两侧都低频用户操作，读改写竞态窗口
    极小可接受（写法与 desktop_launcher._save_ui_pref 同口径）。"""
    import json as _json
    import os as _os
    import xiaoju3 as _x3
    body = request.get_json(silent=True) or []
    # 支持批量格式 [{key, value}, ...]（桌宠面板三开关）
    if isinstance(body, list):
        updates = body
    else:
        # 兼容旧格式 {name, enabled}
        updates = [{"key": "desktop_pet_enabled", "value": bool(body.get("enabled"))}]
    path = _os.path.join(_x3.AGENT_STATE_DIR, "ui_pref.json")
    try:
        data = {}
        if _os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = _json.load(f)
        for u in updates:
            k = str(u.get("key") or "").strip()
            if k.startswith("desktop_pet_"):
                data[k] = bool(u.get("value"))
        tmp = path + ".pettmp"
        with open(tmp, "w", encoding="utf-8") as f:
            _json.dump(data, f, ensure_ascii=False, indent=1)
        _os.replace(tmp, path)
        return jsonify({"code": 200})
    except Exception as e:
        return jsonify({"code": 500, "error": str(e)}), 500


@app.route("/api/plugins/toggle", methods=["POST"])
@_relay_forbidden
def api_plugins_toggle():
    """插件启停开关（插件管理面板，2026-10-28）：{name, enabled} →
    plugin_loader.set_enabled（持久禁用集+原子换装，工具白名单/意图即时
    同步）。权限口径与既有 /api POST 族一致（本机/局域网信任域）。"""
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    enabled = bool(body.get("enabled"))
    if not name:
        return jsonify({"ok": False, "error": "name 必填"}), 400
    try:
        import plugin_loader
        plugin_loader.set_enabled(name, enabled)
        return jsonify({"ok": True, "name": name, "enabled": enabled,
                        "loaded": sorted(plugin_loader.loaded_plugins()),
                        "rejected": plugin_loader.rejected_plugins()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/plugins")
def api_plugins():
    """插件/技能清单+上下文标签聚合（UI 一期输入扩展栏消费，2026-10-25）。

    skills=内置工具名（tool_registry 派生）；plugins=外部插件元数据；
    context=上下文标签（doc_ingest 计数+video_ingest 任务态）。全 try/except
    降级——插件缺席字段给空，绝不 500。"""
    data = {"skills": [], "plugins": [], "context": {}}
    try:
        import tool_registry
        data["skills"] = [t["name"] for t in tool_registry.TOOL_MANIFEST
                          if t.get("in_protocol", True)]
        # 去重（2026-11-05 顺手修）：desktop_* 等既在登记表又带 handler 的
        # 条目会双计；域包条目（dispatch=domain）已在 plugin_tool_names
        # 内部过滤，此处再兜一道并集去重
        seen = set(data["skills"])
        data["skills"] += [n for n in tool_registry.plugin_tool_names()
                           if n not in seen]
    except Exception:
        pass
    try:
        import plugin_loader
        data["plugins"] = [
            {"name": p["plugin"].get("name"),
             "version": str(p["plugin"].get("version", "")),
             "desc": str(p["plugin"].get("desc", "")),
             "tools": len(p["plugin"].get("tools") or []),
             "enabled": plugin_loader.is_enabled(p["plugin"].get("name"))}
            for p in plugin_loader.loaded_plugins().values()]
        data["disabled"] = plugin_loader.disabled_plugins()
    except Exception:
        pass
    try:
        import sqlite3 as _sq
        import os as _os
        import xiaoju3 as _x3
        dbp = _os.path.join(_x3.AGENT_STATE_DIR, "plugins",
                            "doc_ingest", "knowledge.db")
        if _os.path.isfile(dbp):
            db = _sq.connect(dbp)
            try:
                # schema 自愈：清单 SQL 引用 ingested_at，但列要等插件首次
                # 摄取才由 _ensure_ingested_at_col 补——旧库先查就 no such
                # column 被 except 吞成空清单。此处幂等补列（已存在即跳过）。
                db.execute("ALTER TABLE chunks ADD COLUMN ingested_at TEXT")
                db.commit()
            except Exception:
                pass
            data["context"]["doc_count"] = db.execute(
                "SELECT COUNT(DISTINCT doc_path) FROM chunks").fetchone()[0]
            # 文档清单（前端标签点击弹层消费，2026-10-26）——最近摄取的块
            # 靠前（MAX(rowid) 近似），上限 20 防超长清单撑爆浮层。
            # 文档管理器补充：size=原文件真实大小（文件还在时），否则切片
            # 文本长度近似；ingested_at=入库时间（老数据 NULL 如实传空）
            rows = db.execute(
                "SELECT doc_path, MAX(doc_title) AS t, COUNT(*) AS n, "
                "SUM(LENGTH(text)) AS sz, MIN(ingested_at) AS ts "
                "FROM chunks GROUP BY doc_path "
                "ORDER BY MAX(rowid) DESC LIMIT 20").fetchall()
            docs = []
            for r in rows:
                size = ""
                try:
                    if r[0] and os.path.isfile(r[0]):
                        raw = os.path.getsize(r[0])
                        size = (f"{raw / 1024 / 1024:.1f} MB"
                                if raw >= 1024 * 1024
                                else f"{max(1, raw // 1024)} KB")
                except Exception:
                    size = ""
                if not size and r[3]:
                    size = f"约 {max(1, r[3] // 1024)} KB 文本"
                docs.append({"path": r[0], "title": r[1] or "",
                             "chunks": r[2], "size": size,
                             "ingested_at": r[4] or ""})
            data["context"]["docs"] = docs
            db.close()
    except Exception:
        pass
    try:
        import plugin_loader as _pl2
        rec = _pl2.loaded_plugins().get("video_ingest")
        if rec:
            m = rec["module"]
            job = getattr(m, "_JOB", {}) or {}
            data["context"]["video_job"] = job.get("state", "")
            if job.get("title"):
                data["context"]["video_last"] = str(job["title"])[:24]
    except Exception:
        pass
    return jsonify({"code": 200, "data": data})


# ==================== UI 三期附件直读（2026-10-26 队长纠偏） ====================
# 上传≠建知识库：解析出的全文（截断）挂为「下一次对话」的注入上下文——
# 像给大模型发附件一样，让 AI 直接看到文件并基于它回答（不用再问
# "知识库里怎么说"）。对话发起时 _take_doc_attachments 一次性消费。
_DOC_ATTACH = {"items": []}          # [{name, text}]
_DOC_ATTACH_LOCK = threading.Lock()
_DOC_ATTACH_PER_FILE = 2500          # 单文件字符截断（队长口径总量 3000-5000 字内）
_DOC_ATTACH_TOTAL = 5000             # 附件总量截断（先上传先占坑）


def _doc_attach_store(pairs):
    """待读附件批量入库：每文件截断+总量截断。返回实际挂载的文件名列表。"""
    stored, total = [], 0
    for name, text in pairs:
        text = (text or "").strip()[:_DOC_ATTACH_PER_FILE]
        if total + len(text) > _DOC_ATTACH_TOTAL:
            text = text[:max(0, _DOC_ATTACH_TOTAL - total)]
        if not text:
            break
        with _DOC_ATTACH_LOCK:
            _DOC_ATTACH["items"].append({"name": name, "text": text})
        total += len(text)
        stored.append(name)
    if stored:
        print(f"[attach] staged: files={stored} chars={total}", flush=True)
    return stored


def _take_doc_attachments(message):
    """消费待读附件：有则把全文块拼在用户消息前（一次性绑定下一次对话），
    无则原样返回。位置/儿童锁/斜杠指令等前置钩子仍吃原始消息（调用序：
    钩子在前、本函数在 smart_ask 调用点）。"""
    with _DOC_ATTACH_LOCK:
        atts = _DOC_ATTACH["items"]
        _DOC_ATTACH["items"] = []
    if not atts:
        return message
    blocks = [f"【附件 {a['name']} 全文】\n{a['text']}" for a in atts]
    print(f"[attach] injected into chat: files={[a['name'] for a in atts]} "
          f"chars={sum(len(a['text']) for a in atts)}", flush=True)
    return ("\n\n".join(blocks)
            + "\n\n（以上为用户上传的附件全文，请基于附件内容回答用户问题）"
            + f"\n\n用户消息：{message}")


def _doc_attach_replace(stash):
    """替换语义挂载（2026-10-26 Bug②闭环）：一次就绪批=全量待注入，后到
    为准（与截图互斥同构）。doc_upload / knowledge remount 共用；stash 空
    时不动作（保留旧批——前端芯片还显示着它，清了反而制造幽灵态）。"""
    if not stash:
        return []
    with _DOC_ATTACH_LOCK:
        _DOC_ATTACH["items"] = []
    with _SHOT_LOCK:
        _SHOT_ATTACH["path"] = None
    return _doc_attach_store(stash)


@app.route("/api/knowledge/doc/remount", methods=["POST"])
@_relay_forbidden
def api_knowledge_doc_remount():
    """历史文档一键重挂为附件（知识库文档管理器 2026-10-26）：知识库清单
    里点文档 → 重新走上传同链挂为下一次对话的注入上下文（📎 芯片复活）。
    首选原文件重解析（与上传行为完全一致）；原文件已不在则从 chunks 按
    chunk_index 拼回（截断口径同上传）。"""
    data = request.get_json(silent=True) or {}
    path = str(data.get("path") or "").strip()
    if not path:
        return jsonify({"code": 400, "error": "没有收到文档路径"}), 400
    try:
        import sqlite3 as _sq
        import xiaoju3 as _x3
        dbp = os.path.join(_x3.AGENT_STATE_DIR, "plugins", "doc_ingest",
                           "knowledge.db")
        if not os.path.isfile(dbp):
            return jsonify({"code": 404, "error": "知识库还没有建立"}), 404
        db = _sq.connect(dbp)
        title = db.execute(
            "SELECT doc_title FROM chunks WHERE doc_path=? LIMIT 1",
            (path,)).fetchone()
        if not title:
            db.close()
            return jsonify({"code": 404, "error": "该文档不在知识库里"}), 404
        name = title[0] or os.path.basename(path)
        text, source = "", "file"
        if os.path.isfile(path):
            try:
                import plugin_loader
                rec = plugin_loader.loaded_plugins().get("doc_ingest")
                extract = rec["module"]._extract_text if rec else None
                if extract:
                    text = str(extract(path)).strip()
            except Exception:
                text = ""
        if not text:
            rows = db.execute(
                "SELECT text FROM chunks WHERE doc_path=? "
                "ORDER BY chunk_index", (path,)).fetchall()
            text = "\n".join(r[0] or "" for r in rows).strip()
            source = "chunks"
        db.close()
        if not text:
            return jsonify({"code": 422,
                            "error": "原文与切片都取不到内容，无法挂载"}), 422
        stored = _doc_attach_replace([(name, text)])
        if not stored:
            return jsonify({"code": 422, "error": "挂载失败（内容为空）"}), 422
        size = ""
        if source == "file":
            try:
                raw = os.path.getsize(path)
                size = (f"{raw / 1024 / 1024:.1f} MB" if raw >= 1024 * 1024
                        else f"{max(1, raw // 1024)} KB")
            except Exception:
                size = ""
        return jsonify({"code": 200, "data": {
            "ok": True, "name": stored[0], "chars": len(text),
            "size": size, "source": source}})
    except Exception as e:
        return jsonify({"code": 500, "error": f"重挂失败：{e}"}), 500


@app.route("/api/knowledge/doc/delete", methods=["POST"])
@_relay_forbidden
def api_knowledge_doc_delete():
    """彻底删除知识库文档（知识库文档管理器 2026-10-26）：DELETE 该
    doc_path 全部切片行——text 与 embedding BLOB 同行同删（向量即列，
    删行即删向量，无独立向量库残留）。"""
    data = request.get_json(silent=True) or {}
    path = str(data.get("path") or "").strip()
    if not path:
        return jsonify({"code": 400, "error": "没有收到文档路径"}), 400
    try:
        import sqlite3 as _sq
        import xiaoju3 as _x3
        dbp = os.path.join(_x3.AGENT_STATE_DIR, "plugins", "doc_ingest",
                           "knowledge.db")
        if not os.path.isfile(dbp):
            return jsonify({"code": 404, "error": "知识库还没有建立"}), 404
        db = _sq.connect(dbp)
        n = db.execute("SELECT COUNT(*) FROM chunks WHERE doc_path=?",
                       (path,)).fetchone()[0]
        if not n:
            db.close()
            return jsonify({"code": 404, "error": "该文档不在知识库里"}), 404
        db.execute("DELETE FROM chunks WHERE doc_path=?", (path,))
        db.commit()
        db.close()
        print(f"[knowledge] deleted: {path} chunks={n}", flush=True)
        return jsonify({"code": 200, "data": {"ok": True, "chunks": n}})
    except Exception as e:
        return jsonify({"code": 500, "error": f"删除失败：{e}"}), 500


@app.route("/api/doc_attach/clear", methods=["POST"])
def api_doc_attach_clear():
    """手动清空待读附件（前端附件标签 ✕）。"""
    with _DOC_ATTACH_LOCK:
        n = len(_DOC_ATTACH["items"])
        _DOC_ATTACH["items"] = []
    if n:
        print(f"[attach] cleared: {n} item(s)", flush=True)
    return jsonify({"code": 200, "data": {"ok": True}})


# ==================== UI 三期截图提问（切片 b，2026-10-26） ====================
# 📷 截图就绪仓：划选 PNG 路径暂存于此，下一次对话走 GLM-4V-Flash 视觉链
# （vision_tools.vision_ask_image，图片+问题→文字回答）——本地小模型不看图，
# 截图提问天然强制云端（与 #278 高危词强制云端同构）。一次性消费。
_SHOT_ATTACH = {"path": None}
_SHOT_LOCK = threading.Lock()


def _take_screenshot():
    """消费就绪截图（一次性）。"""
    with _SHOT_LOCK:
        path = _SHOT_ATTACH["path"]
        _SHOT_ATTACH["path"] = None
    if path:
        print(f"[shot] injected into chat: {path}", flush=True)
    return path


@app.route("/api/screenshot/stage", methods=["POST"])
@_relay_forbidden
def api_screenshot_stage():
    """暂存划选 PNG（前端 js_api snip_now 拿到路径后调用）。"""
    data = request.get_json(silent=True) or {}
    path = str(data.get("path") or "").strip()
    if not path or not os.path.isfile(path):
        return jsonify({"code": 400, "error": "截图文件不存在"}), 400
    with _SHOT_LOCK:
        _SHOT_ATTACH["path"] = path
        with _DOC_ATTACH_LOCK:
            if _DOC_ATTACH["items"]:
                _DOC_ATTACH["items"] = []   # 截图与文本附件互斥：后到为准
    sz = os.path.getsize(path)
    size = (f"{sz / 1024 / 1024:.1f} MB" if sz >= 1024 * 1024
            else f"{max(1, sz // 1024)} KB")
    print(f"[shot] staged: {path} ({size})", flush=True)
    return jsonify({"code": 200, "data": {"ok": True, "size": size}})


@app.route("/api/screenshot/clear", methods=["POST"])
def api_screenshot_clear():
    """手动撤销就绪截图（前端 📷 标签 ✕）。"""
    with _SHOT_LOCK:
        _SHOT_ATTACH["path"] = None
    print("[shot] cleared", flush=True)
    return jsonify({"code": 200, "data": {"ok": True}})


def _vision_reply_for(shot_path, question):
    """视觉链应答（同步；GLM-4V-Flash 看图回答）。异常兜底人话不 500。
    🔴 OCR 链接批（2026-11-04 主线收官）：本地 OCR 优先——xiaomi-ocr-0
    提取图中文字（免费/热态秒级/离线），命中"图里什么字/读一下/写了啥"
    类文本意图时直接组答（文字全文+来源标注），云端 GLM-4V 只兜视觉语义
    问题（"图里有什么/什么颜色/谁在"）与 OCR 失败。云端 401 期（上午
    实锤）本地链保命。"""
    # ① 本地 OCR 优先链
    try:
        import ocr_local
        if ocr_local.ocr_available():
            text = ocr_local.extract_text(shot_path)
            if text:
                asked = (question or "").strip()
                # 文本意图判定：空问题/问字/读/写/念/提取/翻译面
                import re as _re
                text_intent = (not asked) or bool(_re.search(
                    r"什么字|写了|写的|读一?下|念|提取|文字|内容|多少|价格"
                    r"|号码|账号|地址|验证码|截图里.*说|说的是", asked))
                if text_intent:
                    shown = text if len(text) <= 1200 else text[:1200] + "…（过长截断）"
                    return (f"图里的文字我认出来啦：\n\n{shown}\n\n"
                            f"（由本地 OCR 识别，免费秒出～想问图里其他细节"
                            f"可以再问我哦）")
                # 非文本意图：OCR 结果作为附加上下文喂云端（提高视觉链准确率）
                # ——落云端链时带上 OCR 文本
                try:
                    from vision_tools import vision_ask_image
                    return vision_ask_image(
                        shot_path, question,
                        extra_context=f"（图中文字已被本地 OCR 提取：{text[:400]}）")
                except TypeError:
                    pass   # 旧签名无 extra_context 形参——直落纯云端
    except Exception as e:
        print(f"[ocr-link] 本地 OCR 链异常（落云端兜底）: {e}", flush=True)
    # ② 云端 GLM-4V 兜底（原链）
    try:
        from vision_tools import vision_ask_image
        return vision_ask_image(shot_path, question)
    except Exception as e:
        return f"❌ 视觉链异常：{e}"


@app.route("/api/doc_upload", methods=["POST"])
@_relay_forbidden
def api_doc_upload():
    """UI 三期上传入口（2026-10-26 队长纠偏：附件直读≠建知识库）——前端
    文件选择器拿到的绝对路径 → doc_ingest._extract_text 解析全文（pdf/
    txt/md/docx/xlsx/代码文本；20MB/加密/损坏人话兜底）→ 截断挂为下一次
    对话的注入上下文。多文件逐个解析（单次上限 5 个）；❌ 人话逐文件透传。"""
    data = request.get_json(silent=True) or {}
    paths = data.get("paths") or []
    if not isinstance(paths, list) or not paths:
        return jsonify({"code": 400, "error": "没有收到文件路径"}), 400
    try:
        import plugin_loader
        rec = plugin_loader.loaded_plugins().get("doc_ingest")
        extract = rec["module"]._extract_text if rec else None
    except Exception:
        extract = None
    if extract is None:
        return jsonify({"code": 503, "error": "doc_ingest 插件未装载"}), 503
    allowed = (".txt", ".md", ".pdf", ".docx", ".xlsx",
               ".py", ".js", ".json")
    results, stash = [], []
    for p in paths[:5]:
        p = str(p).strip()
        if os.path.splitext(p)[1].lower() not in allowed:
            results.append({"path": p, "ok": False,
                            "message": "仅支持文档（txt/md/pdf/docx/xlsx）"
                                       "与代码文件（py/js/json）"})
            continue
        try:
            text = str(extract(p))
            if not text.strip():
                raise RuntimeError("提取后没有可用文本（可能是扫描件图片 PDF）")
            sz = os.path.getsize(p)
            size = (f"{sz / 1024 / 1024:.1f} MB" if sz >= 1024 * 1024
                    else f"{max(1, sz // 1024)} KB")
            stash.append((os.path.basename(p), text))
            results.append({"path": p, "ok": True, "message": "已就绪",
                            "size": size})
        except Exception as e:
            results.append({"path": p, "ok": False, "message": str(e)[:120]})
    if stash:
        # 替换语义（2026-10-26 阻断 Bug②）：一次上传=一批，后到为准——
        # 旧 append 累积会让换传的旧文档滞留待注入（真机：同书传两次=双份）。
        # _doc_attach_replace 内含 stash 空时不动作：全失败时保留旧批
        #（前端芯片还显示着它，清了反而制造幽灵态）。
        stored = _doc_attach_replace(stash)
    for r in results:
        if r["ok"] and r["path"] and os.path.basename(r["path"]) not in stored:
            r["ok"] = False   # 超总量被截掉的文件如实标失败
            r["message"] = "附件总量已达上限（先上传的优先）"
    return jsonify({"code": 200, "data": {"ok_count": len(stored),
                                          "total": len(results),
                                          "names": stored,
                                          "results": results}})


@app.route("/api/plugin_debug")
@_relay_forbidden
def api_plugin_debug():
    """插件总线 frozen 诊断（#348 三期侦察，只读零副作用）。

    实抓：frozen 标志/sys.path 头部/meta_path 类型/外部目录+扫描/已载清单/
    faster_whisper 试导入（含完整 traceback）——一期侦察临时端点，根因
    定案后保留作运维诊断位。"""
    import sys as _sys
    info = {"frozen": bool(getattr(_sys, "frozen", False)),
            "executable": _sys.executable,
            "sys_path_head": _sys.path[:8],
            "meta_path_types": [type(m).__name__
                                for m in __import__("importlib").machinery.path_hooks
                                ] if False else [type(m).__name__ for m in _sys.meta_path]}
    try:
        import plugin_loader
        ed = plugin_loader.external_dir()
        info["external_dir"] = ed
        info["external_dir_exists"] = os.path.isdir(ed)
        info["scan"] = [n for n, _, _ in plugin_loader.scan()]
        info["loaded"] = list(plugin_loader.loaded_plugins())
        info["rejected"] = plugin_loader.rejected_plugins()
        deps = os.path.join(ed, "_deps")
        info["deps_exists"] = os.path.isdir(deps)
        info["deps_has_fw"] = os.path.isdir(os.path.join(deps, "faster_whisper"))
        if deps not in _sys.path:
            _sys.path.insert(0, deps)
        try:
            import faster_whisper
            info["faster_whisper_import"] = faster_whisper.__version__
        except Exception:
            import traceback
            info["faster_whisper_error"] = traceback.format_exc()[-900:]
        # 现场重放全部扫描插件（validate+setup 逐步 traceback）——失败者
        # 现形于 replay[name]，成功者记 setup_ok
        replay = {}
        try:
            for name, path, origin in plugin_loader.scan():
                if name in plugin_loader.loaded_plugins():
                    continue   # 已载入的重放会重复 setup，跳过
                module = plugin_loader._import_plugin(name, path, origin)
                raw = getattr(module, "PLUGIN", None)
                plugin = raw() if callable(raw) and not isinstance(raw, dict) else raw
                replay["plugin_keys"] = sorted(plugin.keys())
                replay["level"] = plugin.get("level")
                replay["tools_names"] = [t.get("name") for t in plugin.get("tools") or []]
                replay["intents_names"] = [t.get("name") for t in plugin.get("intents") or []]
                errs = plugin_loader._validate(plugin, path, set())
                replay["validate_errors"] = errs
                setup_fn = plugin.get("setup")
                if callable(setup_fn):
                    logs = []
                    try:
                        setup_fn({"data_dir": os.path.join(ed, name),
                                  "log": lambda m: logs.append(str(m))})
                        replay["setup_ok"] = True
                    except Exception:
                        replay["setup_error"] = traceback.format_exc()[-700:]
                    replay["setup_log"] = logs
        except Exception:
            replay["replay_error"] = traceback.format_exc()[-700:]
        info["replay"] = replay
    except Exception as e:
        import traceback
        info["probe_error"] = traceback.format_exc()[-900:]
    return jsonify({"code": 200, "data": info})


@app.route("/api/ha/devices")
def api_ha_devices():
    """HA 实体清单（小工具面板「家电列表」卡，只读文本形态）。

    home_tools.get_ha_devices 原样输出（文本清单——控制仍走对话）。"""
    try:
        from home_tools import get_ha_devices
        text = get_ha_devices()
    except Exception as e:
        text = f"❌ 获取HA设备列表失败: {e}"
    return jsonify({"code": 200, "data": {"text": text}})


# 天气端点内存缓存（#351 聚合面板一期：15 分钟 TTL——open-meteo 免费源
# 礼貌节流；进程内单例，无需持久化）
_WEATHER_CACHE = {"ts": 0.0, "payload": None}
_WEATHER_CACHE_TTL = 900   # 秒


@app.route("/api/weather")
def api_weather():
    """当前天气（左侧聚合面板天气卡，#351 一期只读端点）。

    search_tools.weather_now（open-meteo 链，8s 超时）+ 15 分钟内存缓存；
    任何异常降级为 code=503 + error 文案——前端显示"暂无数据"，绝不崩面板。"""
    import time as _time
    now = _time.time()
    if _WEATHER_CACHE["payload"] is not None and now - _WEATHER_CACHE["ts"] < _WEATHER_CACHE_TTL:
        return jsonify({"code": 200, "data": _WEATHER_CACHE["payload"]})
    try:
        from search_tools import weather_now
        data = weather_now()
        _WEATHER_CACHE["ts"] = now
        _WEATHER_CACHE["payload"] = data
        return jsonify({"code": 200, "data": data})
    except Exception as e:
        # 缓存过期且刷新失败：回退旧数据（标注 stale）优于硬报错
        if _WEATHER_CACHE["payload"] is not None:
            stale = dict(_WEATHER_CACHE["payload"])
            stale["stale"] = True
            return jsonify({"code": 200, "data": stale})
        return jsonify({"code": 503, "error": f"天气服务暂不可用: {e}"}), 503


@app.route("/api/balance")
def api_balance():
    """DeepSeek 余额查询 API：{code, data:{balance, currency, today_usage, is_peak}}。"""
    if not CLOUD_KEY:
        return _balance_fallback("未配置 DEEPSEEK_API_KEY，无法查询余额")
    headers = {"Authorization": f"Bearer {CLOUD_KEY}"}
    try:
        resp = requests.get(CLOUD_BALANCE_URL, headers=headers, timeout=10)
        raw = resp.json()
        if "balance_infos" in raw and len(raw["balance_infos"]) > 0:
            info = raw["balance_infos"][0]
            return jsonify({
                "code": 200,
                "data": {
                    "balance": float(info.get("total_balance", 0)),
                    "currency": info.get("currency", "CNY"),
                    "today_usage": 0.0,   # 文档口径：今日消耗统计未接入，恒 0.0
                    "is_peak": False,
                }
            })
        return _balance_fallback("余额接口返回格式异常")
    except Exception as e:
        return _balance_fallback(f"余额查询失败: {e}")


# === 🗣️ 聊天链·一句话派活前置拦截（批60，2026-11-08 老板真机实锤修复）===
# 事故：手机聊天框说「看下香橙派温度」落进 LLM 工具链，LLM 选了 HA 查询
# （198.18.4.0:8123 超时 10s，原始报错串直吐老板，前端 [思考] 卡死）。
# 修法：聊天文本先过 mesh_intent 规则层——命中（提醒/传感器/推送三族）
# 直达调度器真实派发，绝不进 LLM、不碰 HA；未命中返回 None 透传
# （绝不吞消息，LLM 链照旧）。等待上限 3 秒，超时回「已派活后台执行」
# ——前端 3 秒内必有人话（P0-2 兜底），绝不卡死。
def _mesh_recent_done_result(cap, window_secs=60):
    """批60：取最近 window_secs 秒内同 cap 的 done 任务结果（缓存直回）。

    背景：sensor.poll 全链（派发→中继→L0 心跳取件→执行→回报）常态略超
    3 秒等待窗——首问回「正在干」，结果落地后 60 秒内再问同句直接秒回
    真实读数，绝不重复派发刷任务表。无命中返回 None。"""
    try:
        from agent_state import mesh_scheduler as _sched
        from agent_state.mesh_scheduler import T_DONE
        now = time.time()
        snap = _sched.load_tasks()
        best = None
        for t in snap.values():
            if not isinstance(t, dict) or t.get("cap") != cap:
                continue
            if t.get("status") != T_DONE or not t.get("result"):
                continue
            created = float(t.get("created_at") or 0)
            if now - created > window_secs:
                continue
            if best is None or created > float(best.get("created_at") or 0):
                best = t
        return (best or {}).get("result")
    except Exception:
        return None


def _mesh_inflight_task(cap, window_secs=60):
    """批60：60 秒内同 cap 的在途任务（queued/dispatched）——防连问重复派发。"""
    try:
        from agent_state import mesh_scheduler as _sched
        from agent_state.mesh_scheduler import T_QUEUED, T_DISPATCHED
        now = time.time()
        snap = _sched.load_tasks()
        for t in snap.values():
            if not isinstance(t, dict) or t.get("cap") != cap:
                continue
            if t.get("status") in (T_QUEUED, T_DISPATCHED) and \
                    now - float(t.get("created_at") or 0) <= window_secs:
                return t
    except Exception:
        pass
    return None


def _mesh_intent_intercept(user_msg, wait_secs=3.0):
    """聊天框人话 → mesh 规则层 → 调度器。命中返回人话回复串，未命中 None。

    [批60 安全口径] 派活=高权限动作（与 /api/mesh/auto_dispatch 同级）：
    非 LV4 造物主命中规则 → 不真派发，回人话拒绝始（防访客设备探测
    内网设备信息/滥派任务）。"""
    try:
        from agent_state import mesh_intent as _intent
        from agent_state import mesh_scheduler as _sched
        from agent_state import identity_manager as _idm
        from agent_state.mesh_scheduler import T_DONE, T_DEAD
    except Exception:
        return None
    try:
        if not _idm.is_creator(_idm.current_identity()):
            tasks_probe, _ = _intent.parse_intent(str(user_msg or ""))
            if tasks_probe:
                return ("🔐 派活是主人的专属权限——这台设备还没和主人配对。"
                        "请在电脑端扫码配对后再试。")
            return None
        tasks, _reply = _intent.parse_intent(str(user_msg or ""))
    except Exception:
        return None
    if not tasks:
        return None
    # 📦 60 秒结果缓存：sensor.poll 链路常态 5-9 秒（中继心跳周期）——
    # 刚查过直接秒回真实读数；还在途则不重复派发，只回预期管理人话。
    if any(t["cap"] == "sensor.poll" for t in tasks):
        cached = _mesh_recent_done_result("sensor.poll")
        if cached:
            return ("🍊 %s（刚查过的实时读数）" % _mesh_fmt_sensor(cached))
        if _mesh_inflight_task("sensor.poll"):
            return ("🍊 香橙派正在查（约十秒出结果）——马上再问一句，"
                    "小橘就能拿到读数给你啦。")
    dispatched = []
    base_key = "chat-%d" % int(time.time() * 1000)
    for i, t in enumerate(tasks):
        ok, task, _created = _sched.submit(
            cap=t["cap"], payload=t["payload"],
            deadline=t.get("deadline"),
            idempotency_key="%s-%d" % (base_key, i),
            meta={"source": "chat_intercept", "text": user_msg,
                  "desc": t["desc"]})
        if ok and task:
            dispatched.append(task)
    if not dispatched:
        return None
    # 快任务（sensor.poll/notify.push）轮询最多 wait_secs 秒拿真实结果；
    # timer.cron 到点才回报（L0 自旋），不等待直接给即时回执。
    waitable = [t for t in dispatched if t.get("cap") != "timer.cron"]
    results = {}
    deadline = time.time() + wait_secs
    while waitable and time.time() < deadline:
        snap = _sched.load_tasks()
        pending = []
        for t in waitable:
            cur = snap.get(t.get("task_id")) or {}
            st = cur.get("status")
            if st == T_DONE:
                results[t["task_id"]] = ("done", cur.get("result") or {})
            elif st == T_DEAD:
                results[t["task_id"]] = ("dead", {})
            else:
                pending.append(t)
        waitable = pending
        if waitable and time.time() < deadline:
            time.sleep(0.3)
    lines = []
    for t in dispatched:
        cap = t.get("cap")
        tid = t.get("task_id")
        desc = (t.get("meta") or {}).get("desc") or cap
        hit = results.get(tid)
        if hit is None:
            if cap == "timer.cron":
                lines.append("⏰ %s——到点小橘准时喊你。" % desc)
            else:
                lines.append("🍊 %s——活已派给香橙派，它正在干，结果稍后回报。" % desc)
            continue
        outcome, data = hit
        if outcome == "done" and cap == "sensor.poll":
            lines.append("🍊 %s" % _mesh_fmt_sensor(data))
        elif outcome == "done" and cap == "notify.push":
            lines.append("🔔 已推送：「%s」" % (data.get("pushed") or ""))
        else:
            lines.append("⚠️ %s：香橙派这次没干成（已自动重试仍失败），"
                         "小橘回头再替你看一眼。" % desc)
    return "\n".join(lines)


def _mesh_fmt_sensor(data):
    """批61：sensor.poll 结果 → 人话（温度/负载/内存），双通道共用。"""
    temps = data.get("temps_c") or []
    temp_s = ("/".join("%.1f" % float(x) for x in temps) + " ℃") \
        if temps else "读数缺席"
    mem_s = ""
    if data.get("mem_available_mb") and data.get("mem_total_mb"):
        mem_s = "，内存可用 %d/%d MB" % (data["mem_available_mb"],
                                         data["mem_total_mb"])
    return "香橙派体温 %s，负载 %.2f%s" % (temp_s,
        float(data.get("load1") or 0.0), mem_s)


def _mesh_stream_frames(user_msg, max_wait=30.0):
    """批61 P0-1（老板死命令「发一次过一会直接出结果」）：流式通道派活
    一次发问自动出结果——同一条 SSE 连接内挂起等真实回报。

    前端语义（console.js / mobile_app.js 现成行为，零前端改动）：
      answer 帧 = 打字机状态行（"正在让香橙派执行…"）；
      done 帧   = 最终结果整气泡替换（含 source=🍊 派活）。

    返回值：命中 → 帧序列生成器 [(etype, data), ...]；未命中 → None
    （调用方继续走 LLM 链，绝不吞消息）。

    流程：① 60 秒缓存秒回真实读数 → ② 在途任务收养（不重复派发，
    挂起等它落地）→ ③ 新派发+挂起等待（sensor.poll 全链常态 5-21s，
    中继心跳周期决定下限，上限 max_wait=30s——前端看门狗帧间隔 90s/
    总长 190s，30s 挂起零风险）→ ④ timer.cron 即时回执不等待。
    超时仍没回报 → done 帧人话收口（前端绝不卡死）。"""
    try:
        from agent_state import mesh_intent as _intent
        from agent_state import mesh_scheduler as _sched
        from agent_state import identity_manager as _idm
        from agent_state.mesh_scheduler import T_DONE, T_DEAD
    except Exception:
        return None
    try:
        if not _idm.is_creator(_idm.current_identity()):
            tasks_probe, _ = _intent.parse_intent(str(user_msg or ""))
            if tasks_probe:
                refusal = ("🔐 派活是主人的专属权限——这台设备还没和主人配对。"
                           "请在电脑端扫码配对后再试。")

                def _refusal_frames():
                    yield ("done", {"reply": sanitize_for_web(refusal),
                                    "source": "🍊 派活"})
                return _refusal_frames()
            return None
        tasks, _reply = _intent.parse_intent(str(user_msg or ""))
    except Exception:
        return None
    if not tasks:
        return None

    def _frames():
        sink = []
        # ① 60 秒结果缓存：刚查过直接秒回真实读数（零派发零等待）
        if any(t["cap"] == "sensor.poll" for t in tasks):
            cached = _mesh_recent_done_result("sensor.poll")
            if cached:
                yield ("done", {"reply": sanitize_for_web(
                    "🍊 %s（刚查过的实时读数）" % _mesh_fmt_sensor(cached)),
                    "source": "🍊 派活"})
                return
        # ② 在途任务收养：连问不重复派发，直接挂起等同一条任务落地
        adopt = None
        if any(t["cap"] == "sensor.poll" for t in tasks):
            adopt = _mesh_inflight_task("sensor.poll")
        if adopt is not None:
            dispatched = [adopt]
        else:
            dispatched = []
            base_key = "chat-%d" % int(time.time() * 1000)
            for i, t in enumerate(tasks):
                ok, task, _created = _sched.submit(
                    cap=t["cap"], payload=t["payload"],
                    deadline=t.get("deadline"),
                    idempotency_key="%s-%d" % (base_key, i),
                    meta={"source": "chat_intercept", "text": user_msg,
                          "desc": t["desc"]})
                if ok and task:
                    dispatched.append(task)
        if not dispatched:
            yield ("done", {"reply": sanitize_for_web(
                "⚠️ 香橙派暂时联系不上，小橘先记下了，回头再替你看一眼。"),
                "source": "🍊 派活"})
            return
        waitable = [t for t in dispatched if t.get("cap") != "timer.cron"]
        for t in dispatched:
            if t.get("cap") == "timer.cron":
                desc = (t.get("meta") or {}).get("desc") or t.get("cap")
                sink.append("⏰ %s——到点小橘准时喊你。" % desc)
        if waitable:
            desc0 = (waitable[0].get("meta") or {}).get("desc") or "任务"
            if sink:
                yield ("answer", {"delta": "\n".join(sink) + "\n"})
            # 状态行：打字机气泡（用户全程只发一次消息）
            yield ("answer", {"delta": "🍊 正在让香橙派「%s」，结果马上回来…"
                              % desc0})
            deadline = time.time() + max_wait
            results = {}
            while waitable and time.time() < deadline:
                snap = _sched.load_tasks()
                pending = []
                for t in waitable:
                    cur = snap.get(t.get("task_id")) or {}
                    st = cur.get("status")
                    if st == T_DONE:
                        results[t["task_id"]] = ("done", cur.get("result") or {})
                    elif st == T_DEAD:
                        results[t["task_id"]] = ("dead", {})
                    else:
                        pending.append(t)
                waitable = pending
                if waitable and time.time() < deadline:
                    time.sleep(0.4)
            for t in dispatched:
                cap = t.get("cap")
                tid = t.get("task_id")
                desc = (t.get("meta") or {}).get("desc") or cap
                hit = results.get(tid)
                if hit is None:
                    sink.append("🍊 %s——活已派给香橙派，它正在干，结果马上"
                                "回来（小橘盯着呢，不用再问）。" % desc)
                    continue
                outcome, data = hit
                if outcome == "done" and cap == "sensor.poll":
                    sink.append("🍊 %s（刚出炉的实时读数）"
                                % _mesh_fmt_sensor(data))
                elif outcome == "done" and cap == "notify.push":
                    sink.append("🔔 已推送：「%s」" % (data.get("pushed") or ""))
                else:
                    sink.append("⚠️ %s：香橙派这次没干成（已自动重试仍失败），"
                                "小橘回头再替你看一眼。" % desc)
        yield ("done", {"reply": sanitize_for_web("\n".join(sink)),
                        "source": "🍊 派活"})
    return _frames()


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """聊天 API：直连 brain.smart_ask，返回 {code, data:{reply, source}}。

    不经 main.py 的 handle_message 路由层，也不写 QQ/网页双通道记忆
    （架构设计文档 §2 图注口径）；控制台侧问答成功后落盘
    history_console.json（50 条滚动截断，功能文档 §12 口径）。
    """
    try:
        data = request.get_json(silent=True) or {}
        user_msg = data.get("message", "")
        if not user_msg:
            return jsonify({"code": 400, "error": "消息不能为空"})

        # 🧠 长期记忆统一入口（2026-11-21 实抓根因修复）：控制台闲聊走下面
        # 「云端直连」分支时在这之前就 return 了，brain._smart_ask_impl 里的
        # _remember_user_facts 永远跑不到——生产一个多月 long_term.memories
        # 只落 1 条就是这条路径导致的。这里在一切分流之前先记一次；
        # smart_ask 内部仍会再调一次，save_memory 按内容去重不会重复。
        try:
            brain._remember_user_facts(user_msg)
        except Exception:
            pass

        # 🛡️ M2.7 V1-③（2026-11-01 榫卯裁决）：中继来源×提权/裁决指令族一律
        # 403——中继只能聊天绝不能提权；/approve //deny 为本机裁决专属（中继
        # 不得自批自己的挂起请求）。
        if _relay_elevation_denied(user_msg):
            return _relay_elevation_403()
        # 🧑‍⚖️ M2.7 V1-⑤：本机 /approve //deny 优先裁决中继挂起队列（队列空
        # 返回 None 继续走儿童锁等既有链路——两队列互不干扰）
        relay_verdict = _relay_pending_adjudicate(user_msg)
        if relay_verdict is not None:
            return jsonify({"code": 200,
                            "data": {"reply": sanitize_for_web(relay_verdict),
                                     "source": "🔒 审批"}})
        # 🛡️ M2.7 V1-⑤：中继×高危词族（brain._danger_cloud_hit 纯函数）→
        # 挂起队列+「已挂起待审批」回复（绝不执行；本机 /approve 裁决）。
        if getattr(g, "relay", False) and brain._danger_cloud_hit(user_msg):
            return jsonify({"code": 200,
                            "data": {"reply": _relay_pending_suspend(user_msg),
                                     "source": "🔒 审批"}})

        # 🚌 统一指令分发总线（切片 a，2026-10-28）：控制台适配层——强拦截
        # 任务（选股/幂运算钓饵）秒回提示+后台推送（ui_events 气泡），与
        # QQ 通道同源同语义（design_multiterminal_future.md §一）。总线只
        # 做路由分发；ack 为瞬态提示不落历史，结果走气泡推送。
        _bus_state = {"ack": None}

        def _bus_reply(text):
            if _bus_state["ack"] is None:
                _bus_state["ack"] = text
            else:
                try:
                    import ui_events
                    ui_events.publish("bus_reply", reply=text,
                                      source="📣 总线")
                except Exception:
                    pass

        if main.CommandBus.dispatch(str(user_msg), _bus_reply,
                                    {"channel": "console"}):
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(_bus_state["ack"] or ""),
                         "source": "📣 总线"}
            })

        # 🗣️ 一句话派活前置拦截（批60）：聊天框人话命中 mesh 规则族
        # （提醒/传感器/推送）→ 真实派发+3秒内人话，绝不进 LLM/不碰 HA。
        _mesh_reply = _mesh_intent_intercept(user_msg)
        if _mesh_reply is not None:
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(_mesh_reply),
                         "source": "🍊 派活"}
            })

        # 📍 位置指令（2026-10-02 隐私口径）：与 QQ 通道同一处理逻辑
        # （system_handler.location_command；命中即系统消息返回，不进大脑）
        location_reply = system_handler.location_command(user_msg)
        if location_reply is not None:
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(location_reply),
                         "source": "⚙️ 系统"}
            })
        memo_reply = main.try_memory_disclosure_hook(user_msg)
        if memo_reply is not None:
            return jsonify({"code": 200,
                            "data": {"reply": memo_reply,
                                      "source": "💭 回忆"}})

        # 🔒 儿童锁裁决 + ✍️ 创作者署名（2026-10-02 批次②）：与 QQ 通道
        # 同一 main 函数；网页控制台视为成人设备（is_console=True）
        child_reply = main.handle_child_command(user_msg, user_id="console",
                                                is_console=True)
        if child_reply is not None:
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(child_reply),
                         "source": "⚙️ 系统"}
            })
        if user_msg.strip() == "/creator":
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(system_handler.creator_command()),
                         "source": "⚙️ 系统"}
            })

        # 📋 待办指令族拦截（2026-10-04 Bug 1 修复 + 尾巴 3 过程卡片）：控制台
        # 与 QQ 同一指令链（todo_handler.handle_todo_command），命中即返回——不进模型、
        # 不落对话历史，与 /creator 特判同口径；user_id/group_id 传 None：门禁
        # 走全局等级，提取完成通知仅打印控制台日志（无 QQ 上下文）。
        # 尾巴 3：复用 <think> 协议出"指令处理"折叠卡——console.js 渲染入口
        # 对任何含 <think> 的回复出卡（THINK_BLOCK_RE 全局守卫），QQ 链路剥
        # <think> 故过程仅控制台可见，与模型消息同一渲染管线、零前端改动。
        todo_steps = []
        todo_reply = todo_handler.handle_todo_command(user_msg, user_msg, None, None,
                                                      steps=todo_steps)
        if todo_reply is not None:
            process = "".join("\n· " + s for s in todo_steps)
            reply = "<think>[指令处理]" + process + "</think>" + todo_reply
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(reply),
                         "source": "⚙️ 指令"}
            })

        # === 🛡️ 指令菜单（2026-10-04 控制台接线，修"/help 落 LLM"：api_chat
        #     此前只接位置/儿童锁/creator/待办四类拦截，/help 从未接线 →
        #     落 smart_ask 走 LLM；QQ 通道 main.py:774 一直正常）。别名与
        #     main 同款；等级取全局（控制台视为成人设备口径，同 child 块）；
        #     菜单经 sanitize_for_web 与同级拦截块同口径 ===
        if user_msg.strip().lower() in ("/help", "help", "菜单", "帮助", "指令"):   # B2c 后补：裸 help/大小写不敏感（幻觉回执实证）
            from plugins.help_menu import get_help_menu
            menu = get_help_menu(main.permission_manager.current_level)
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(menu),
                         "source": "⚙️ 系统"}
            })

        # === 🛡️ 控制台斜杠指令接线（C' 第一批，2026-10-04）：位置/儿童锁/
        # creator/待办族/help 由上方既有拦截块负责，其余斜杠走本拦截——
        # 只复用 main 既有函数与 permission_manager 单例，main.py 零改动；
        # /send_image 永久排除（QQ 专属 CQ 通道）
        intercept = _console_slash_intercept(user_msg)
        if intercept is not None:
            reply, source = intercept
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(reply),
                         "source": source}
            })

        history = data.get("history") or []
        # 🎯 意图路由直达（#247，2026-10-05）：与 QQ 链路同源 main 共用函数
        # ——记账/电子书/联网搜索三意图控制台直达不进模型；未命中/❌ 返回
        # None 透传 smart_ask（绝不吞消息）。最近设备操作注入顺带补齐
        # （指代消解上下文，与 QQ 链路对齐）。
        history = brain.purge_polluted_history(main._inject_recent_actions(history, user_msg=user_msg))
        intent_reply = main.handle_intent_command(user_msg, history)
        if intent_reply is not None:
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(intent_reply),
                         "source": "⚙️ 指令"}
            })
        # ☁️ 控制台闲聊强制云端（2026-10-28 队长拍板"本地毒话术根除"）：
        # 非工具语境的普通对话直连云端大脑（与 QQ 接管同构）；本地小脑只剩
        # 工具场景。云端异常/不可用回退 smart_ask 旧链。
        if (os.environ.get("XIAOJU3_QQ_CLOUD_TAKEOVER", "1") == "1"
                and not main._NEED_BRAIN_RE.search(user_msg)):
            cloud = main.console_cloud_chat(user_msg, history)
            if cloud is not None:
                reply = sanitize_for_web(cloud)
                try:
                    _append_console_history(user_msg, reply, "☁️ 云端")
                except Exception:
                    pass
                return jsonify({
                    "code": 200,
                    "data": {"reply": reply, "source": "☁️ 云端"}
                })
            # ☁️ None → **绝不回退本地毒话术**
            return jsonify({
                "code": 200,
                "data": {"reply": "小橘网络有点小问题，主人稍后再试试嘛～🐾",
                         "source": "🐾 兜底"}
            })
        print(f"[香橙派收到消息] {user_msg}")
        # 控制台=owner 本机语境（与 relationship.tone_prefix 同源兜底）：
        # 不传 user_id 时 persona 段 uid 空串→控制台人格永不生效（冒烟实锤）
        # 📷 截图就绪 → 视觉链分流（2026-10-26 切片 b）：图片走 GLM-4V-Flash
        # （本地小模型不看图），一次性消费；无截图维持原链
        shot = _take_screenshot()
        if shot:
            reply = _vision_reply_for(shot, user_msg)
            return jsonify({
                "code": 200,
                "data": {"reply": sanitize_for_web(reply), "source": "📷 视觉"}
            })
        reply, source = smart_ask(_take_doc_attachments(user_msg),
                                  history, user_id="owner")
        print(f"[香橙派生成回复] 来源: {source}")
        # 🛡️ Web 出口净化（纵深防御）：smart_ask 共享链路可能带回 QQ 专用 CQ 码
        # （face 表情码 / [CQ:image] 表情包等），网页无法解析——返回与落盘前统一
        # 转换（face→Emoji、image→[表情]、其余剥除），网页永不显示方括号原文；
        # QQ 通道（main.py /onebot → NapCat）不经此处，CQ 发图能力不受影响。
        reply = sanitize_for_web(reply)
        # 历史持久化失败不影响问答返回（尽力落盘）
        try:
            _append_console_history(user_msg, reply, source)
        except Exception as persist_err:
            print(f"[控制台历史落盘失败] {persist_err}")
        return jsonify({
            "code": 200,
            "data": {"reply": reply, "source": source}
        })
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        return jsonify({"code": 500, "error": str(e)}), 500


def _sse_frame(event, payload):
    """SSE 帧构造（event + 单行 JSON data，帧尾双换行）。"""
    import json as _json
    return f"event: {event}\ndata: {_json.dumps(payload, ensure_ascii=False)}\n\n"


@app.route("/api/chat/stream", methods=["POST"])
def api_chat_stream():
    """思维链真流式 SSE 端点（2026-10-05 C2，#244；docs/
    STREAMING_COT_IMPL.md §三）：直连 brain.smart_ask_stream，增量经
    think/tool/answer 事件流出，done 事件收口（含净化后完整 reply +
    source，与旧 /api/chat 最终态同形并同样落盘）。

    事件协议（text/event-stream）：
      event: think   data: {"delta": "..."}   首轮增量（含思考块）
      event: tool    data: {"name": "..."}    工具执行前通知
      event: answer  data: {"delta": "..."}   汇总轮增量
      event: done    data: {"reply": 全文, "source": 标签}
      event: error   data: {"error": "..."}   异常（前端据此回退旧路）

    实现：generator 内同步调 smart_ask_stream（on_event 直接 yield——
    回调转生成器经闭包队列；流式期间本请求线程被占用，并发由
    ThreadingWSGIServer 多线程承担）。原 /api/chat 一字不动（QQ/刷新/
    回放/TTS/回退共用）。

    斜杠指令拦截（2026-10-05 C3a，修 C' 在流式通道失效的回归）：
    generator 起始处先过 _console_slash_intercept（与 api_chat 同款），
    命中 → 不流式，直接发一个 done 事件（reply+source 已净化），前端
    照常渲染——指令不是流式内容，一次性 done 最简。
    """
    data = request.get_json(silent=True) or {}
    user_msg = data.get("message", "")
    if not user_msg:
        return jsonify({"code": 400, "error": "消息不能为空"}), 400
    # 🧠 长期记忆统一入口（2026-11-21，与 api_chat 同款）：流式通道同样可能在
    # 进入 brain 之前就走云端分支，记忆抽取必须在这里先落一次。
    try:
        brain._remember_user_facts(user_msg)
    except Exception:
        pass
    # 🛡️ M2.7 V1-③（与 api_chat 同步补，防 C3a 式回归）：中继来源×提权/
    # 裁决指令族一律 403——403 在流开始前直回（隧道桥原样透传状态码+人话，
    # 手机端可见原因，绝不静默）。
    if _relay_elevation_denied(user_msg):
        return _relay_elevation_403()
    # 🛡️ M2.7 V1-⑤：中继×高危词族 → 挂起队列 + 单帧 done「已挂起待审批」
    # （绝不执行；本机控制台 /approve //deny 裁决——本端点即控制台主通道）。
    if getattr(g, "relay", False) and brain._danger_cloud_hit(user_msg):
        return Response(
            _sse_frame("done", {"reply": _relay_pending_suspend(user_msg),
                                "source": "🔒 审批"}),
            mimetype="text/event-stream")
    # 🚫 硬性过滤（2026-10-28）：工具执行原始日志/解读轮不作为聊天历史
    history = brain.purge_polluted_history(data.get("history") or [])
    print(f"[香橙派收到消息][流式] {user_msg}")
    # [批47c] 在请求线程取出本请求的身份上下文快照（闭包变量）。
    # generator 执行时 flask.g 可能已失效，故此处只读一次；下方两个
    # 新线程 runner 各用 ctx.copy() 独立副本，PC/手机并发绝不串号。
    _ident_ctx = getattr(g, "xj3_identity_ctx", None)

    def generate():
        _t_stream0 = time.time()   # M2.11.4：think_secs 数据源（丢卡案还原用时胶囊）
        # 🧑‍⚖️ M2.7 V1-⑤：本机 /approve //deny 裁决中继挂起队列（单帧 done
        # 短路；队列空返回 None 继续走下方既有拦截链——儿童锁/斜杠等）。
        relay_verdict = _relay_pending_adjudicate(user_msg)
        if relay_verdict is not None:
            yield _sse_frame("done", {"reply": sanitize_for_web(relay_verdict),
                                      "source": "🔒 审批"})
            return
        # 🚌 总线切片 a（流式适配，2026-10-28）：强拦截任务（选股等）秒回
        # ack——单帧 answer（前端骨架屏立即落地成文字气泡）+ done 收口；
        # 异步结果经 ui_events "bus_reply" 事件推气泡（前端已监听）。
        _bus_state = {"ack": None}

        def _bus_reply(text):
            if _bus_state["ack"] is None:
                _bus_state["ack"] = text
            else:
                try:
                    import ui_events
                    ui_events.publish("bus_reply", reply=text,
                                      source="📣 总线")
                except Exception:
                    pass

        if main.CommandBus.dispatch(str(user_msg), _bus_reply,
                                    {"channel": "console"}):
            ack = _bus_state["ack"] or ""
            yield _sse_frame("answer", {"delta": ack})
            yield _sse_frame("done", {"reply": ack, "source": "📣 总线"})
            return
        # 🗣️ 一句话派活前置拦截（批61 P0-1 老板死命令重做：一次发问自动
        # 出结果）：命中 mesh 规则族 → answer 状态行 + 同连接挂起等真实
        # 回报 + done 推结果（用户全程只发一次消息）。同步 3 秒轮询形态
        # 仅保留在 /api/chat 兜底通道。
        _mesh_frames = _mesh_stream_frames(user_msg)
        if _mesh_frames is not None:
            for _etype, _edata in _mesh_frames:
                yield _sse_frame(_etype, _edata)
            return
        # 📷 截图就绪 → 视觉链分流（2026-10-26 切片 b，最高优先）：同步
        # 视觉应答走单帧 done（与下方斜杠拦截同款短路形态）——本地小模型
        # 不看图，截图提问天然强制云端
        shot = _take_screenshot()
        if shot:
            reply = sanitize_for_web(_vision_reply_for(shot, user_msg))
            yield _sse_frame("done", {"reply": reply, "source": "📷 视觉"})
            return
        # 🛡️ 前置系统指令拦截（2026-10-07 A'，修 C3a 拦截缺口）：api_chat
        # 779-823 的四类前置块（位置/儿童锁/creator/待办族）此前只在同步
        # 通道存在——_console_slash_intercept 设计上不含这四类（"防重复
        # 接线"注释假设 api_chat 的块兜底，但流式是独立端点，假设落空），
        # 流式控制台发 /todos 等会漏进大脑（实测：本地模型幻觉无参
        # extract_todos 工具调用 → 用户收到"❌ 缺少参数：需要提供 url"）。
        # 此处与 api_chat 同款平移，命中即 done 单帧短路；口径逐字对齐
        # （儿童锁 is_console=True 控制台=成人设备、待办族 <think> 指令卡）。
        location_reply = system_handler.location_command(user_msg)
        if location_reply is not None:
            yield _sse_frame("done", {
                "reply": sanitize_for_web(location_reply),
                "source": "⚙️ 系统"})
            return
        memo_reply = main.try_memory_disclosure_hook(user_msg)
        if memo_reply is not None:
            yield _sse_frame("done", {
                "reply": sanitize_for_web(memo_reply),
                "source": "💭 回忆"})
            return
        child_reply = main.handle_child_command(user_msg, user_id="console",
                                                is_console=True)
        if child_reply is not None:
            yield _sse_frame("done", {
                "reply": sanitize_for_web(child_reply),
                "source": "⚙️ 系统"})
            return
        if user_msg.strip() == "/creator":
            yield _sse_frame("done", {
                "reply": sanitize_for_web(system_handler.creator_command()),
                "source": "⚙️ 系统"})
            return
        todo_steps = []
        todo_reply = todo_handler.handle_todo_command(user_msg, user_msg, None, None,
                                                      steps=todo_steps)
        if todo_reply is not None:
            process = "".join("\n· " + s for s in todo_steps)
            reply = "<think>[指令处理]" + process + "</think>" + todo_reply
            yield _sse_frame("done", {
                "reply": sanitize_for_web(reply),
                "source": "⚙️ 指令"})
            return
        # 🛡️ 斜杠指令拦截（C3a）：与 api_chat 同款，命中 → 一次性 done
        # （指令不是流式内容；/help 等指令消息不得进模型——C' 接线成果
        # 在流式通道的回归修复）
        intercept = _console_slash_intercept(user_msg)
        if intercept is not None:
            reply, source = intercept
            yield _sse_frame("done", {
                "reply": sanitize_for_web(reply), "source": source})
            return
        # 🎯 意图路由直达（#247，2026-10-05）：与 api_chat 同源共用函数；
        # 命中 → 单帧 done（指令不是流式内容，与上方斜杠拦截同模式）。
        # 最近设备操作注入同款补齐，保证流式/非流式上下文一致。
        nonlocal history   # 重绑外层历史（闭包内赋值须显式声明）
        history = brain.purge_polluted_history(main._inject_recent_actions(history, user_msg=user_msg))
        intent_reply = main.handle_intent_command(user_msg, history)
        if intent_reply is not None:
            yield _sse_frame("done", {
                "reply": sanitize_for_web(intent_reply), "source": "⚙️ 指令"})
            return
        # ⏱️ 硬超时守护常量（云端分支与 smart_ask_stream 分支共用）：
        # 挂死时 SSE 无收口帧 → 前端骨架/思考卡残留，180s 无帧即 error 收口
        _STREAM_HARD_TIMEOUT = 180
        # ☁️ 控制台闲聊强制云端（2026-10-28 队长拍板"本地毒话术根除"）：
        # 非工具语境普通对话直连云端。2026-10-29 思维链找回——旧版单帧
        # answer+done 把 reasoning_content 整段丢掉（前端折叠卡永失）；
        # 现流式回调 think/answer 逐帧转发（与本地 smart_ask_stream 同帧
        # 协议），done 带 <think> 包装全文→前端 finalizeThinkCard 定稿
        # "已思考（用时 X 秒）"折叠卡；云端异常 → 友好兜底单帧 done
        #（绝不回退本地毒话术，也绝不静默断流）。
        if (os.environ.get("XIAOJU3_QQ_CLOUD_TAKEOVER", "1") == "1"
                and not main._NEED_BRAIN_RE.search(user_msg)):
            import queue
            import threading
            q = queue.Queue()
            CDONE = object()   # 哨兵：云端流结束后通知 generator 收口
            holder = {}

            def _cloud_event(ev):
                et = ev.get("type")
                if et in ("think", "answer"):
                    q.put(_sse_frame(et, {"delta": ev.get("delta", "")}))

            def _cloud_runner():
                # [批47c] 身份随「请求上下文」而非线程：用 guard 捕获的
                # Context 的独立副本执行整条云端链，ContextVar 自动生效
                # ——无模块级全局快照、无线程复用串号、无手动清理。
                try:
                    from agent_state import identity_manager as _idm
                    holder["reply"] = _idm.run_in_identity_context(
                        _ident_ctx, lambda: main.console_cloud_chat(
                            user_msg, history, on_event=_cloud_event))
                except Exception as e:
                    holder["error"] = str(e)
                finally:
                    q.put(CDONE)

            threading.Thread(target=_cloud_runner, daemon=True).start()
            # ⏱️ 硬超时守护（与下方 smart_ask_stream 分支同口径）：云端
            # 挂死 180s 无帧即 error 收口，骨架卡不残留
            while True:
                try:
                    item = q.get(timeout=_STREAM_HARD_TIMEOUT)
                except queue.Empty:
                    print(f"⏱️ [云端流式] {_STREAM_HARD_TIMEOUT}s 无收口——"
                          "硬超时，发 error 帧")
                    yield _sse_frame("error", {"error": "响应超时（180s 无进展），"
                                               "请重试或改用同步发送"})
                    return
                if item is CDONE:
                    break
                yield item
            cloud = holder.get("reply")
            if not cloud:
                # ☁️ None → **绝不回退本地毒话术**（2026-10-28 队长拍板）。
                # 旧版此处 `return jsonify(...)` 在 generator 内=零帧断流
                # 死代码（StopIteration 吞值，前端骨架卡挂死到看门狗）——
                # 修为真 done 帧，友好兜底文案照常上屏。
                yield _sse_frame("done", {
                    "reply": "小橘网络有点小问题，主人稍后再试试嘛～🐾",
                    "source": "🐾 兜底"})
                return
            reply = sanitize_for_web(cloud)
            try:
                _append_console_history(user_msg, reply, "☁️ 云端",
                                        think_secs=time.time() - _t_stream0)
            except Exception as persist_err:
                print(f"[控制台历史落盘失败][云端流式] {persist_err}")
            yield _sse_frame("done", {"reply": reply, "source": "☁️ 云端"})
            return
        import json as _json
        import queue
        q = queue.Queue()
        DONE = object()   # 哨兵：smart_ask_stream 返回后通知 generator 收口
        holder = {}

        def on_event(event):
            etype = event.get("type")
            if etype in ("think", "answer", "tool"):
                q.put(_sse_frame(etype, {
                    "delta": event.get("delta", ""),
                    "name": event.get("name", "")}))

        def runner():
            # [批47c] 本地链同样在新线程——用本请求上下文副本执行，
            # 与云端链口径一致（两条链都不再依赖任何全局身份状态）。
            try:
                from agent_state import identity_manager as _idm
                reply, source = _idm.run_in_identity_context(
                    _ident_ctx, lambda: brain.smart_ask_stream(
                        _take_doc_attachments(user_msg), history,
                        on_event=on_event, user_id="owner"))
                # 控制台=owner 语境（persona 修复同 api_chat）
                holder["reply"] = reply
                holder["source"] = source
            except Exception as e:
                holder["error"] = str(e)
            finally:
                q.put(DONE)

        import threading
        threading.Thread(target=runner, daemon=True).start()

        # ⏱️ 硬超时守护（2026-10-10 思考卡残留修复）：runner 挂死（如工具
        # 执行无超时）时 DONE 永不到来，generator 无限阻塞 → SSE 无收口
        # 帧 → 前端思考卡永残留（真机现场）。180s 无帧即发 error 帧收口，
        # 挂死线程为 daemon 随底层超时自灭。（常量定义上移至云端分支前，
        # 2026-10-29 两个分支共用）
        while True:
            try:
                item = q.get(timeout=_STREAM_HARD_TIMEOUT)
            except queue.Empty:
                print(f"⏱️ [流式] {_STREAM_HARD_TIMEOUT}s 无收口——硬超时，"
                      "发 error 帧（runner 可能挂死于工具执行）")
                yield _sse_frame("error", {"error": "响应超时（180s 无进展），"
                                           "请重试或改用同步发送"})
                return
            if item is DONE:
                break
            yield item
        if "error" in holder:
            import traceback
            print(traceback.format_exc())
            yield _sse_frame("error", {"error": holder["error"]})
            return
        reply = sanitize_for_web(holder.get("reply", ""))
        source = holder.get("source", "")
        try:
            _append_console_history(user_msg, reply, source,
                                    think_secs=time.time() - _t_stream0)
        except Exception as persist_err:
            print(f"[控制台历史落盘失败][流式] {persist_err}")
        yield _sse_frame("done", {"reply": reply, "source": source})

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


# ==================== QQ 接入层 webhook（原 :5002 POST /onebot 原样迁入） ====================

@app.route('/onebot', methods=['POST'])
def onebot_webhook():
    """OneBot 11 webhook（LLOneBot 上报；架构合并后 :5003 一个端口承载一切）。

    视图只做两件事：① 解析 JSON；② meta_event 心跳事件打一次性线程标记
    （本次请求的 werkzeug 访问日志由 _HeartbeatAccessFilter 拦截，防刷屏；
    消息类 /onebot 日志不受影响）。业务处理（戳一戳、LLOneBot 容错、
    handle_message 指令族、think 剥离、NapCat 回发）在 main.onebot_event
    纯逻辑函数内，一字未改。
    """
    data = request.get_json(silent=True) or {}

    if data.get('post_type') == 'meta_event':
        _onebot_meta_local.is_meta_event = True

    return main.onebot_event(data)


# ============================ Edge-TTS 语音合成（/api/tts） ============================
# 用户口径：人类少女音、免费无 Key——edge-tts 走微软 Edge 在线朗读接口，
# 免注册、免费、无 API Key。依赖策略沿用红线"延迟导入 + 优雅降级"：服务端
# 未安装时接口返回 501 + 清晰中文提示，绝不让模块 import 崩溃。
DEFAULT_TTS_VOICE = "zh-CN-XiaoxiaoNeural"   # 晓晓：自然温柔的少女音（默认）

# 前端音色参考表（自然女声，GET /api/tts 下发，前端下拉渲染用；
# 互不重复，首个为默认音色）
EDGE_VOICES = [
    {"voice": "zh-CN-XiaoxiaoNeural", "name": "晓晓 · 温柔女声（默认）"},
    {"voice": "zh-CN-XiaoyiNeural",   "name": "晓伊 · 活泼少女音"},
    {"voice": "zh-CN-XiaomoNeural",   "name": "晓墨 · 阳光女声"},
    {"voice": "zh-CN-XiaoqiuNeural",  "name": "晓秋 · 知性女声"},
]


def _edge_tts_synthesize(text, voice):
    """同步封装 edge-tts 合成：asyncio.run 包一层（Flask 同步上下文直接可用），
    收集 Communicate.stream() 的 audio 分片拼接为完整 MP3 bytes 返回。

    stream() 产出 {"type": "audio"|"WordBoundary", ...} 混合分片，只收集
    audio；连接/读取超时由 edge-tts 自身默认值兜底（连接 10s / 读取 60s），
    断网等异常向上抛出、由 /api/tts 统一转 500 JSON。
    """
    import asyncio

    import edge_tts   # 延迟导入：未安装时上层已先行 501，此处正常可用

    async def _collect():
        chunks = []
        async for part in edge_tts.Communicate(text, voice).stream():
            if part.get("type") == "audio":
                chunks.append(part["data"])
        return b"".join(chunks)

    return asyncio.run(_collect())


@app.route("/api/tts", methods=["GET"])
def api_tts_voices():
    """Edge-TTS 音色表：{code, data:{default, voices:[{voice, name}]}}。"""
    return jsonify({
        "code": 200,
        "data": {"default": DEFAULT_TTS_VOICE, "voices": EDGE_VOICES},
    })


@app.route("/api/tts", methods=["POST"])
def api_tts():
    """语音合成 API：JSON {text, voice?} → audio/mpeg 字节流（前端 <audio> 直播）。

    - text 空 → 400 JSON {code, error}；
    - 服务端未安装 edge-tts → 501 JSON {error:"服务端未安装 edge-tts"}；
    - 合成异常（断网/音色非法等）→ 500 JSON {error}（附简短中文原因）。
    """
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify({"code": 400, "error": "文本不能为空"}), 400
    voice = str(data.get("voice") or DEFAULT_TTS_VOICE)

    try:
        import edge_tts   # noqa: F401  延迟导入探测：sys.modules 缺失/置 None 即 ImportError
    except Exception:
        return jsonify({"code": 501, "error": "服务端未安装 edge-tts"}), 501

    try:
        audio = _edge_tts_synthesize(text, voice)
    except Exception as e:
        return jsonify({"code": 500, "error": f"语音合成失败: {e}"}), 500

    if not audio:
        # 服务端在线但未产出任何音频分片：按失败口径处理，不给前端空音频
        return jsonify({"code": 500, "error": "语音合成失败: 未返回音频数据"}), 500
    return Response(audio, mimetype="audio/mpeg")


def _console_slash_intercept(user_msg):
    """控制台斜杠指令拦截（C' 第一批，2026-10-04）：main 分发块
    （main.py:739-883）的控制台复用适配层——只调用 main 既有函数与
    permission_manager 全局单例，main.py 零改动。

    返回 (reply, source) = 命中；None = 未命中（继续走 smart_ask）。
    - /send_image 永久排除：QQ 专属（CQ:image 回 OneBot），控制台无意义；
    - 位置/儿童锁//creator/待办族/help 由 api_chat 既有拦截块负责，不在
      本函数（防重复接线）；
    - /clear 控制台口径：只清 history_console.json（_clear_console_history），
      不动 QQ 双通道记忆文件；
    - 等级门与 main.py 各分支同口径（permission_manager 全局单例，
      控制台单一用户 user_id='console'，权限执行仍收口在既有函数）。
    """
    text = user_msg.strip()

    # ⚙️ /help | 菜单 | 帮助 | 指令：指令菜单（api_chat 有独立 /help 块
    # 在本函数之前——此处补一份，供流式端点等直调场景使用）
    if text.lower() in ("/help", "help", "菜单", "帮助", "指令"):   # B2c 后补：裸 help/大小写不敏感
        from plugins.help_menu import get_help_menu
        return (get_help_menu(main.permission_manager.current_level),
                "⚙️ 系统")

    # 🧩 插件总线（#312 一期）：/plugin_list Lv.2 / /plugin_reload Lv.4——
    # web 通道与 QQ 通道（main.handle_message）同口径；控制台单一用户
    # user_id='console'，权限执行收口 permission_manager 既有单例
    if text == "/plugin_list":
        if main.permission_manager.level_value() < 2:
            return ("⚠️ 查看插件清单需要 Lv.2 权限。", "⚙️ 系统")
        import plugin_loader
        return (plugin_loader.list_reply(), "🧩 插件")
    if text == "/plugin_reload":
        if main.permission_manager.level_value() < 4:
            return ("⚠️ 插件重载是 Lv.4 主人级运维动作（会重建会话上下文）。",
                    "⚙️ 系统")
        import plugin_loader
        ok, fail = plugin_loader.reload_all()
        main.refresh_system_messages()
        return (f"🧩 插件重载完成：{ok} 成功 / {fail} 跳过。"
                f"已启用工具经派生刷新对模型即时生效。", "🧩 插件")

    # ⚙️ 清空会话记忆（/clear | /reset | 清空记忆 | 重置记忆）——控制台
    # 口径：只清控制台历史，QQ 双通道记忆文件不动（与 main.py:739 分叉）
    if text in ("/clear", "/reset", "清空记忆", "重置记忆"):
        _clear_console_history()
        _clear_console_history()
        return ("✨ 控制台对话记忆已清空（仅控制台历史，QQ 通道不受影响）。",
                "⚙️ 系统")

    # 🔑 /register <密码> [昵称]：注册 / 更新注册 → Lv.2（自助）
    if text.startswith("/register"):
        parts = main._arg_after(user_msg, "/register").strip().split(None, 1)
        password = parts[0] if parts else ""
        name = parts[1].strip() if len(parts) > 1 else None
        return (main.permission_manager.register_user(
                    "console", password, name=name), "🔑 权限")

    # ⚙️ /name <昵称>：认领称呼（Lv.2 门在 claim_name 内）
    if text.startswith("/name"):
        return (main.permission_manager.claim_name(
                    "console", main._arg_after(user_msg, "/name")),
                "⚙️ 系统")

    # ⚙️ /reset_fuse：重置工具熔断（Lv.2 门同 main.py:827）
    if text.startswith("/reset_fuse"):
        if main.permission_manager.level_value() < 2:
            return ("❌ 权限不足，该指令需要 Lv.2（普通用户）权限。"
                    "请先 /register <密码> 注册升级。", "⚙️ 系统")
        main.reset_tool_fuse()
        return ("✅ 防死循环熔断计数已重置，工具调用权限已恢复。", "⚙️ 系统")

    # 🔑 /coder_auth <6位动态密码>：TOTP 激活 Lv.3（持久生效）
    if text.startswith("/coder_auth"):
        return (main.permission_manager.activate_lv3(
                    "console", main._arg_after(user_msg, "/coder_auth")),
                "🔑 权限")

    # 🔑 /sudo <6位动态密码>：120 秒写操作窗口（Lv.3 兼容保留，同 main.py:794）
    if text.startswith("/sudo"):
        code = main._arg_after(user_msg, "/sudo")
        if not code:
            return ("用法：/sudo <6位动态密码>——开启 120 秒写操作窗口"
                    "（Lv.3 已可直接写文件，本指令为兼容保留）。", "🔑 权限")
        return (main.permission_manager.open_operation_window(
                    None, totp_code=code), "🔑 权限")

    # 🔑 /lv4_auth 两步流：类 Root 警告 → confirm 双因子授权（同 main.py:802）
    if text.startswith("/lv4_auth"):
        main._ensure_biometric_sim()
        rest = main._arg_after(user_msg, "/lv4_auth")
        if not rest:
            return (main.root_warning(print_warning=False) +
                    "\n\n理解并接受上述风险后，请发送 "
                    "/lv4_auth confirm <6位动态密码> 完成双因子授权。",
                    "🔑 权限")
        if rest.startswith("confirm"):
            totp = rest[len("confirm"):].strip()
            ok, detail = main.permission_manager.lv4_mfa_check(
                "console", {"totp": totp, "biometric": "biometric"})
            if not ok:
                return (f"❌ Lv.4 双因子认证未通过：\n{detail}", "🔑 权限")
            return (main.permission_manager.grant_lv4(
                        "console", {"confirmed": True, "totp": totp,
                                    "biometric": "biometric"}), "🔑 权限")
        return ("用法：/lv4_auth 查看类 Root 警告；"
                "/lv4_auth confirm <6位动态密码> 完成授权。", "🔑 权限")

    # 🔑 /lv4_revoke：撤销主人级权限（立即生效）
    if text.startswith("/lv4_revoke"):
        return (main.permission_manager.revoke_lv4("console"), "🔑 权限")

    # 🧠 灵魂备份（Lv.3+）/ 恢复（Lv.4）——main 既有函数内含等级门
    if text.startswith("/soul_export") or text.startswith("/soul_import"):
        return (main.handle_soul_command(text, user_msg), "🧠 记忆")

    # ⚙️ /gen_log <分享链接>：后台提取开发日志（Lv.3；控制台完成即静默
    # 落 dev_logs 文件夹——QQ 通知路径不适用，其余同 main.py:834）
    if "/gen_log" in user_msg:
        if main.permission_manager.level_value() < 3:
            return ("❌ 权限不足，开发日志提取需要 Lv.3（代码编写者）权限。\n"
                    "请先发送 /coder_auth <6位动态密码> 升级后再试。",
                    "⚙️ 系统")
        log_url = main._arg_after(user_msg, "/gen_log")
        if not log_url.startswith(todo_handler.SHARE_PREFIX):
            return ("⚠️ 请提供正确的 DeepSeek 分享链接，格式："
                    "/gen_log https://chat.deepseek.com/share/...", "⚙️ 系统")

        def _run_console_log_extraction(target_url):
            try:
                import run_link_log
                run_link_log.run_link_log(target_url)
            except Exception as e:
                print(f"⚠️ 控制台日志提取后台报错: {e}")

        threading.Thread(target=_run_console_log_extraction,
                         args=(log_url,), daemon=True).start()
        return ("🔄 收到链接啦！小橘3号正在后台阅读和总结（大约需要 1 分钟）。"
                "完成后日志会自动保存到 dev_logs 文件夹里！", "⚙️ 系统")

    return None


def serve():
    """5003 服务主函数（原 __main__ 逻辑原样抽函数，行为不变）。

    spawn-self 分流（方案 §2）的 dashboard 角色入口：exe 以
    --xj3-role=dashboard 拉起自身时由 desktop_launcher 调用本函数。
    """
    global DASHBOARD_PORT   # P1 端口自愈在 serve 内重绑（global 先声明）
    # 🔒 #222 双版本互斥（2026-11-05 老板批复）：启动最早期——先于任何
    # 库加载/数据触碰。另一版本在跑（含未接锁老版）→ 弹窗+退出。
    # （顺序铁律：互斥在前、端口自愈在后——互斥判定"5003 上是不是另一
    # 个小橘"，是则退出而非换口；只有互斥过了才轮到"外部程序占口→自愈
    # 顺延"的分支，语义不串台。）
    try:
        import single_instance
        _ver = __import__("xiaoju3").XIAOJU3_VERSION
        _test_build = paths.is_test_build()
        _ok, _why = single_instance.acquire(
            test_build=_test_build, version=_ver, port=DASHBOARD_PORT)
        if not _ok:
            print(f"⛔ [互斥] {_why}")
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0, _why + "\n\n本程序即将退出。", "小橘3号 启动拦截", 0x30)
            except Exception:
                pass
            import sys
            sys.exit(2)   # 退出码 2=被互斥拦截（非崩溃，监控可区分）
    except SystemExit:
        raise
    except Exception as _si_e:
        print(f"⚠️ [互斥] 锁异常（放行启动，文件锁/端口层兜底）: {_si_e}")

    # 📸 #222 后悔药：测试版每日首启自动快照 Hindsight（2026-11-05 老板令
    # 「接通快照钩子」）。只测试版触发、watermark 节流；快照失败只告警，
    # 绝不阻断启动。位置在互斥之后——被拦下的实例根本不该碰任何数据。
    if paths.is_test_build():
        try:
            import test_build_tools
            _snap_msg = test_build_tools.lazy_daily_snapshot()
            if _snap_msg:
                print(_snap_msg)
        except Exception as _snap_e:
            print(f"⚠️ [后悔药] 快照钩子异常（不阻断启动）: {_snap_e}")

    # 🧯 P1 端口冲突自愈（2026-11-05 老板令）：互斥过了、5003 仍被占
    # （=外部程序占用，非小橘实例）→ 自动顺延 5004-5008；换口显著提示
    # （前端经同源相对路径请求零改动；NapCat webhook 打印新地址指引）。
    _orig_port = DASHBOARD_PORT
    DASHBOARD_PORT, _shifted = _pick_free_port(DASHBOARD_PORT)
    if _shifted:
        print(f"⚠️ [端口自愈] {_orig_port} 被外部程序占用 → 改用 "
              f"{DASHBOARD_PORT}（NapCat webhook 请同步改为 "
              f"http://127.0.0.1:{DASHBOARD_PORT}/onebot）")

    from xiaoju3_launcher import _redirect_stdio  # 延迟导入：保持现依赖面
    _redirect_stdio("dashboard")  # frozen 入口重定向（步 3）；非 frozen 空操作
    print(f"🍊 小橘3号监控仪表盘已启动（端口 {DASHBOARD_PORT}）")
    _creator = system_handler.get_creator_name()
    if _creator:
        print(f"✍️ 创作者署名：{_creator}")
    print("🔌 QQ 接入层已并入本进程（5002 端口废弃）：webhook 地址 "
          "http://127.0.0.1:5003/onebot，请同步修改 LLOneBot 的 HTTP 上报地址")

    # 💓 心跳 + 多设备互相守望（原 main.py __main__ 启动点，随架构合并移交
    # 本进程拉起：start_heartbeat daemon 线程 + PeerWatch（默认关闭））
    # （待办单向同步已随拆库退役：XIAOJU3_TODOS_DB_PATH 共用 todos.db，
    # 两版读写同一个库，无需同步——2026-10-04 拆库批次）
    main.start_background_services()

    # 🚌 AI 协作总线（2026-10-30 Multi-Agent UI）：SYNC/TASK_BUS 监听线程
    # + /api/collab/{history,send} 两端点（文件变化 → collab_msg SSE 推送
    # → 控制台「协作」Tab 三色气泡；秘书自动回话受 XIAOJU3_BUS_ENABLED 门）
    try:
        import collab_hub
        collab_hub.start_background()
    except Exception as _cb_e:
        print(f"⚠️ [collab] 协作总线启动失败（不影响主流程）: {_cb_e}")

    # 🗄️ 归档调度器（批T18：归档/备份时间用户可设、默认 03:00、错过开机
    # 后 10 分钟内补跑一次、状态可查 /api/archive/status；见 archive_scheduler.py）
    try:
        import archive_scheduler
        archive_scheduler.start_background()
    except Exception as _ar_e:
        print(f"⚠️ [archive] 归档调度器启动失败（不影响主流程）: {_ar_e}")

    # 🌉 PC 隧道守护客户端（M2 任务①，2026-11-01）：手机经云中继加密穿隧回
    # 本机的数据面应答方——XIAOJU3_TUNNEL_ENABLED=1 才启动（缺省关=零行为
    # 变化，对齐 collab_hub BUS_ENABLED 先例）；独立 daemon 线程+独立
    # asyncio loop，绝不 import 阻塞库进主线程/绝不影响 5003（硬前置②红线）。
    try:
        import tunnel_client
        tunnel_client.start_background()
    except Exception as _tc_e:
        print(f"⚠️ [tunnel] 隧道客户端启动失败（不影响主流程）: {_tc_e}")

    # 🚀 openai SDK 后台预热（2026-10-04 启动优化拍板①）：vision_tools 顶层
    # 已惰性化（openai 链 ≈0.6s 移出启动路径），服务就绪后 daemon 线程延迟
    # 补载——用户真用到视觉回退点击时 SDK 已就绪；预热完成前就调用的罕见
    # 场景由 vision_tap_element 入口 _ensure_openai 同步导入兜底
    vision_tools.preheat_openai_async()

    # threaded=True（2026-10-25 救火实锤）：/api/events 页面级 SSE 长连接
    # 占死 werkzeug dev server 的唯一工作线程（threaded 缺省 False）——
    # health/面板/聊天流全阻塞、前端全面假死（看门狗触发+面板"连接中"）。
    # 每连接一线程后 events 常驻连接 daemon 化无害。
    # 📡 LAN 发现应答器与 LAN 访问码已于 2026-12-03 整体拆除
    # （老板令：只留跨网络一条路，局域网概念整体删除）

    app.run(host="0.0.0.0", port=DASHBOARD_PORT, debug=False, threaded=True)


if __name__ == "__main__":
    import multiprocessing
    # PyInstaller 冻结形态安全阀（方案 §2.2）：onefile 子进程引导必需
    multiprocessing.freeze_support()
    serve()
