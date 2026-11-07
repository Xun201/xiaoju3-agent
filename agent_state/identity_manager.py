# -*- coding: utf-8 -*-
"""identity_manager 身份ID 体系（批45，2026-11-06 造物主架构令）。

底层独立账号体系——身份ID (Identity ID) 是全系统唯一通行证：
  - CREATOR_ID（ID-000001）：造物主专属，最高权限，全端唯一
  - GUEST ID（ID-G-xxxxxx）：访客自动分配，持久化（同 QQ/设备跨会话稳定）
  - 权限判断全面从 sender_qq / ip_address 切换到 identity_id

三层架构：
  ① 身份注册/查询（SQLite 持久化映射表 qq/设备指纹 → identity_id）
  ② Adapter 映射（QQ 端/控制台端/中继端各自解析出 identity_id）
  ③ 称呼解锁（仅 identity_id == CREATOR_ID 才允许"用户XUN"；
     访客在 Adapter 层强制改名 [访客-xxx]——模型连他是谁都不知道）

称呼终极规则（造物主补充令）：
  if identity_id == CREATOR_ID:
      注入【身份认证】当前对话者是最高权限，请称呼为"用户XUN"。
  else:
      注入【身份认证】当前对话者是访客，严禁使用"用户XUN"称呼，
      请称呼为"朋友"。
"""
import contextvars
import os
import sqlite3
import threading

# ── 造物主身份ID（配置文件可覆盖；默认 ID-000001）──
CREATOR_ID = (os.environ.get("XIAOJU3_CREATOR_ID", "") or "").strip() \
    or "ID-000001"

_LOCK = threading.Lock()


def _db_path():
    """身份库路径：三级锚（env → xiaoju3.AGENT_STATE_DIR → 模块目录）。"""
    v = os.environ.get("AGENT_STATE_DIR")
    if v:
        return os.path.join(v, "identity.db")
    try:
        import xiaoju3 as _x
        return os.path.join(getattr(_x, "AGENT_STATE_DIR"),
                            "identity.db")
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "identity.db")


def _conn(db=None):
    db = db or _db_path()
    os.makedirs(os.path.dirname(db), exist_ok=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE IF NOT EXISTS bindings ("
              "channel TEXT, external_id TEXT, identity_id TEXT, "
              "bound_at REAL, PRIMARY KEY (channel, external_id))")
    c.commit()
    return c


def _now():
    import time
    return time.time()


# ── ② Adapter 映射层 ───────────────────────────────────────

def resolve_qq(qq, owner_qq=None):
    """QQ 端 Adapter（批47 铁血纪律重写）：外部渠道一律访客。

    QQ 通道=外部通信，不可信——不管 QQ 号是否等于 OWNER_QQ，从 QQ
    进来的消息永远拿访客身份ID（"用户XUN"待遇只在自有客户端解锁）。
    OWNER_QQ 降级为收件配置（收消息用），不再是造物主判据。
    访客 ID 持久绑定（同 QQ 跨会话稳定）。"""
    qq = str(qq or "").strip()
    return _guest_id("qq", qq or "anonymous")


def resolve_internal(credential):
    """小橘内部凭证认证（铁血纪律 2）——唯一的 CREATOR_ID 通道。

    凭证来源（三端同一判据：identity_id == CREATOR_ID）：
      ① 控制台/PC：请求头 XIAOJU3_CREATOR_ID 携带身份ID（回环=本机
         主控，dashboard 注入上下文）
      ② 手机/中继：配对 token 内含签名的身份ID 字段（透传到本函数）
    匹配 CREATOR_ID → CREATOR_ID；不匹配/缺失 → 访客。"""
    c = str(credential or "").strip()
    if c and c == CREATOR_ID:
        return CREATOR_ID
    return _guest_id("internal", c or "unsigned")


def resolve_console(device_fp, is_master=False):
    """控制台/PC 端 Adapter：设备指纹 → 身份ID。

    is_master（主控机器，或 LAN 码验证通过的造物主登录）→ CREATOR_ID；
    其他局域网设备 → 访客 ID（设备指纹持久绑定）。"""
    fp = str(device_fp or "").strip()
    if is_master:
        return CREATOR_ID
    return _guest_id("console", fp or "unknown-device")


def resolve_relay(token_identity, creator_token=None):
    """中继端 Adapter：token 携带的签名身份ID。

    中继配对时颁发的 token 内含 identity_id；造物主主设备配对 token
    颁发 CREATOR_ID，其余颁发访客 ID。此处只做透传校验（签名验证归
    中继层，本函数信任已验签的 identity 字段）。"""
    ident = str(token_identity or "").strip()
    if not ident:
        return _guest_id("relay", "unsigned")
    return ident


def _guest_id(channel, external_id):
    """访客 ID 分配（持久绑定：同外部 ID 永远拿到同一访客 ID）。"""
    import secrets
    with _LOCK:
        c = _conn()
        try:
            row = c.execute("SELECT identity_id FROM bindings "
                            "WHERE channel=? AND external_id=?",
                            (channel, external_id)).fetchone()
            if row:
                return row[0]
            gid = "ID-G-" + secrets.token_hex(3)
            c.execute("INSERT INTO bindings VALUES (?,?,?,?)",
                      (channel, external_id, gid, _now()))
            c.commit()
            return gid
        finally:
            c.close()


# ── 权限判定 ───────────────────────────────────────────────

def is_creator(identity_id):
    """最高权限判定——全系统唯一判据：identity_id == CREATOR_ID。"""
    return str(identity_id or "").strip() == CREATOR_ID


def level_of(identity_id):
    """身份等级：creator / guest。"""
    return "creator" if is_creator(identity_id) else "guest"


# ── ③ 称呼解锁与防冒充 ─────────────────────────────────────

CREATOR_TITLE = "用户XUN"   # 造物主补充令：称呼精准定死（弃旧称）

# ── 请求级身份上下文（批47c 并发加固）：ContextVar 天然按上下文隔离 ──
# 依据（Python 官方 docs.python.org/3/library/contextvars.html）：
#   ① 「Context managers that have state should use Context Variables instead
#      of threading.local() to prevent their state from bleeding to other
#      code unexpectedly, when used in concurrent code.」
#   ② 「Since each thread has its own context stack」——新线程默认不继承
#      上下文，跨线程必须显式 copy_context().run()。
#   ③ 「Attempting to enter an already entered context, including contexts
#      entered in other threads, raises a RuntimeError.」——故每个 runner
#      用 Context.copy() 拿独立副本，绝不共用同一个 Context 对象。
# 结论：旧的模块级 _SNAPSHOT 单值 dict 已彻底删除——它是并发串号根因
#（最后写入者覆盖全局身份）；现在身份只存在于「每请求一份的 Context」里，
# 随闭包生命周期 GC，无全局状态、无需清理、PC/手机并发绝不串号。
_IDENTITY_VAR = contextvars.ContextVar("xiaoju3_identity", default=None)


def set_current_identity(identity_id):
    """当前请求身份注入（dashboard 鉴权层调用——Header 校验后）。"""
    _IDENTITY_VAR.set(str(identity_id or "").strip() or None)


def current_identity(default_guest=True):
    """读当前上下文身份；未注入=访客（default_guest）或 None。"""
    ident = _IDENTITY_VAR.get()
    if ident:
        return ident
    return _guest_id("internal", "anonymous") if default_guest else None


def clear_current_identity():
    """请求结束清理（复位当前上下文，防线程/上下文复用串号）。"""
    _IDENTITY_VAR.set(None)


def capture_identity_context():
    """请求线程调用：捕获当前上下文快照（含身份 ContextVar）。

    每请求一份，作为闭包变量传进流式 generator；O(1) 拷贝、随闭包
    GC，无需全局映射或显式清理。"""
    return contextvars.copy_context()


def run_in_identity_context(ctx, fn, *args, **kwargs):
    """新线程调用：用独立副本进入请求上下文执行，身份随请求而非线程。

    用 ctx.copy() 而非 ctx.run()：官方明确同一 Context 被并发/跨线程
    重复进入会抛 RuntimeError——每个 runner 拿自己的副本即可并发安全。
    ctx 为 None（无 guard，如 QQ 链/测试直调）时退化为普通调用，
    此时 current_identity() 按默认访客处理。"""
    if ctx is None:
        return fn(*args, **kwargs)
    return ctx.copy().run(fn, *args, **kwargs)


def display_name(identity_id, claimed_name=""):
    """Adapter 层强制命名权（认 ID 不认名）。

    creator → 放行自称名（或默认"用户XUN"）；
    访客 → 强制改写为 [访客-xxx]——哪怕自称 XUN/[👑 创造者]，模型
    看到的名字永远是被系统改写后的，冒充在入口就被隔离。"""
    if is_creator(identity_id):
        return (str(claimed_name or "").strip()) or CREATOR_TITLE
    short = str(identity_id or "").replace("ID-G-", "")[:6] or "guest"
    return f"[访客-{short}]"


def auth_prompt_segment(identity_id):
    """System Prompt 身份认证硬注入（造物主令 if/else 精准形态）。

    [批47b 措辞修正] 最高权限等级=LV4（开发者）；身份ID 绑定的专属
    称呼"XUN"有且只有一个（最高权限名字可配置，但当前且唯一=XUN）。
    返回注入文本——拼接处只管加，判定逻辑全在本函数（焊死）。"""
    if is_creator(identity_id):
        return ("【身份认证】当前对话者是 LV4（最高权限，开发者本人），"
                f"请称呼为\"{CREATOR_TITLE}\"——这个称呼有且只有一个，"
                "专属于当前身份。")
    return ("【身份认证】当前对话者是访客（非 LV4），严禁使用\""
            f"{CREATOR_TITLE}\"称呼，请称呼为\"朋友\"。")


def identity_view():
    """诊断视图：当前绑定表（管理用）。"""
    with _LOCK:
        c = _conn()
        try:
            rows = c.execute("SELECT channel, external_id, identity_id "
                             "FROM bindings ORDER BY bound_at DESC "
                             "LIMIT 50").fetchall()
            return {"creator_id": CREATOR_ID,
                    "bindings": [{"channel": r[0], "external_id": r[1],
                                  "identity_id": r[2]} for r in rows]}
        finally:
            c.close()
