"""小橘3号 · 工具分发层。

按《架构设计文档》§6（2026-10-02 权限重构定稿）：唯一入口 execute_tool，
if/elif 逐一分发 14 项白名单工具（13 项 + 新增 restart_service 自身重启，
Lv.4 专属），无注册表；文件读写以 realpath 前缀校验限制在 WORKSPACE 内
（防路径逃逸），read_file 截断 1000 字符。

权限门禁（§7 用户指令新表 + 2026-09-30 免逐次动态密码指令）：
- web_search：Lv.1 不设限（联网搜索属游客能力）；
- read_file / list_files：Lv.2（旧口径 LV1 可读，用户调整点）；
- adb_tap / adb_swipe / adb_screenshot / ui_tap_element / vision_tap_element：
  Lv.4 主人级门禁（2026-10-02 权限重构：ADB 全套升档，含视觉点击）；
- write_file：Lv.3 等级门禁保留（等级 < 3 仍拒）。已是 Lv.3 直接放行，
  不再要求逐次动态密码（用户指令 2026-09-30：对已认证 Lv.3 用户免逐次
  /sudo，体验连贯）；permission 层 lv3_operation_ok / open_operation_window
  API 保留（/sudo 仍可主动开窗），仅 tools 层不再强制；
- control_ha_device：domain 自动路由（2026-10-02 权限重构定稿）——
  home_tools.is_dangerous_entity（lock/valve/阀/gas/DANGER_ENTITIES 自定义）
  为真 → Lv.4 门禁；六类安全 domain → Lv.3 门禁（安全家居升档）；
  操作级双因子已删除（/lv4_auth 授权级验证保留）；
- system_manage / restart_service：Lv.4 等级门禁（操作级双因子与二次确认
  已删除），component 名校验防注入，pip 装卸经 subprocess 封装（可 mock）；
  restart_service 语义 = 先答复后 2 秒自尽（threading.Timer + os._exit），
  复活链 Linux 为 start.sh 守护、Windows 为 desktop_launcher 监督（批次②）。

execute_tool 向后兼容扩展：execute_tool(tool_name, args, permission_manager,
credentials=None)；credentials 参数保留（历史签名兼容，当前无消费方）。

视觉回退（用户指令 2026-09-30，代码级强制）：ui_tap_element 经 Lv.3 门禁
后调用底层 UI 解析，解析失败（返回串以 ❌ 开头：未找到元素/解析异常/
点击失败）时先做短路检查——VISION_MODEL / VISION_KEY 任一未配置
（None 或空串均按 falsy 判定）→ 直接返回"❌ 未配置视觉模型，无法执行
点击"，绝不调用 vision_tap_element（ADB 截图、云端请求与等待全部避免，
不空跑）；已配置才继续直接调用 vision_tap_element（同 element_name），
全程对模型透明（模型只拿到最终结果，无需多轮对话）；视觉结果原样返回，
若视觉也失败（❌ 开头或错误串含"失败"）在末尾追加 VISION_API_URL /
VISION_KEY 配置检查指引。
防循环：回退只发生一次——vision 结果无论成败都直接返回，绝不再触发
任何重试或二次回退。

上下文记忆（最近设备操作）：control_ha_device / adb_tap / adb_swipe 执行
成功后追加 1 条 {ts, tool, detail} 到 agent_state/recent_actions.json
（只保留最近 5 条，原子写入，异常吞掉绝不影响工具返回值）；读取类工具
（adb_screenshot 等）不记录。get_recent_actions 供接入层注入上下文做指代消解。
"""
import json
import os
import subprocess   # noqa: F401（锚：SystemManageTests patch tools.subprocess；
                    #  system_tools._pip_run 晚绑定 getattr 生效口）
import threading
import time

import tool_registry
import emergency_fuse
from xiaoju3 import WORKSPACE, AGENT_STATE_DIR, VISION_MODEL, VISION_KEY

# ── tests mock 锚位（P5 收官批 2026-11-05 保留声明）──
# 以下命名空间属性是 tests 的 patch.object / import 期直改绑定的锚点，
# 生产链路已改走各域包晚绑定（file/web/ha/todo/android/memory/system_
# tools），但必须保留在本模块：
#   threading        ← RestartServiceTests patch tools.threading.Timer
#   todo_extractor   ← test_tools/test_todo_extractor patch tools.todo_extractor.*
#   adb_* / vision_tap_element / ui_tap_element
#                    ← test_tools import 期直改绑定（107-111 行）+ test_brain
#                       回退链端到端 patch tools.ui_tap_element 等
#   VISION_MODEL / VISION_KEY ← 视觉配置短路 patch（test_tools:1019-1021 等）
#   home_tools.get_ha_devices / control_ha_device
#                    ← test_tools:639/650 patch tools.control_ha_device
from plugins import todo_extractor      # noqa: F401（锚）
from adb_tools import adb_screenshot, adb_tap, adb_swipe   # noqa: F401（锚）
from vision_tools import vision_tap_element   # noqa: F401（锚）
from android_ui_tools import ui_tap_element   # noqa: F401（锚）
from home_tools import get_ha_devices, control_ha_device   # noqa: F401（锚）
from search_tools import web_search   # noqa: F401（锚：WebSearchDispatchTests
                                       #  patch tools.web_search + web_tools
                                       #  晚绑定 getattr 生效口）

# ── file 域兼容 re-export 已拆除（P5 收官批 2026-11-05：一个版本周期到，
#    外部零引用+白盒锚已随域包迁移；tests C 节同步删除）──

# 工具白名单（15 项）：唯一真相 = tool_registry.TOOL_MANIFEST（2026-10-04
# model_tool 合并钩子，docs/ARCHITECTURE_BOUNDARY.md §3.3）——白名单/权限组/
# prompts 工具协议段三处全部由登记表派生，brain 侧直接引用本清单（双清单
# 手工同步退役）；锚：tests/test_tools.py 一致性 + test_brain.py 数量（15 不变）。
TOOL_WHITELIST = tool_registry.whitelist_names()

# 高危工具集合（语义更新为 §7 新门禁，逐工具门禁见模块 docstring 与
# execute_tool 内实现，不再共用单一 LV3 前置门禁）——登记表派生（2026-10-04）
DANGER_TOOLS = tool_registry.danger_set()

# 需 Lv.2 / Lv.3 / Lv.4 等级的工具分组（2026-10-02 权限重构定稿）——
# 登记表 level 字段派生（含 send_image 非协议能力声明，level=4、不进白名单）
_LV2_TOOLS = tool_registry.level_set(2)
_LV3_TOOLS = tool_registry.level_set(3)
_LV4_TOOLS = tool_registry.level_set(4)

# （_DENY_OUTSIDE / 沙箱文案已随 file 域迁 file_tools，经顶部 re-export
#  提供——此处不再重复定义，保证 tools._DENY_OUTSIDE 与 file_tools 同一对象）


def _so_gate_cond(tool_name, args):
    """给法条 gate 的工具层事实：write_file 区分「新建」与「覆盖」
    （老板 12-13：新建不管、覆盖要问——判据 os.path.exists）。"""
    if tool_name != "write_file":
        return None
    a = args or {}
    path = a.get("path") or a.get("file") or a.get("file_path") or a.get("target")
    if not path:
        return None
    try:
        import os as _os
        return {"target_exists": _os.path.exists(path)}
    except Exception:
        return None


def _audit_safe_item(tool_name, args):
    """审计痕脱敏：只留 工具名＋路径（≤120 字），其余字段一律以「<省略>」占位
    ——content/body/text/password/token/secret 等任何值永不落盘（隐私红线）。"""
    a = args or {}
    path = a.get("path") or a.get("file") or a.get("file_path") or a.get("target") or ""
    out = {"tool": tool_name, "path": str(path)[:120]}
    for k in a:
        if k not in ("path", "file", "file_path", "target"):
            out[k] = "<省略>"
    return out


def _deny_high_risk(tool_name, args):
    """风险分级拍板门（第一期 P1-2）：risk_class=high 且无 confirmed
    凭据时发协作台请示卡（@老板 → 前端 HITL 卡片渲染）并返回待拍板
    文案。测试态（XIAOJU3_TEST_MODE=1）只返回文案不推卡（零副作用）。
    返回 ⏸️ 前缀（非 ❌）——不算拒绝，不进防死循环熔断计数。

    [批111 架构 3.3b 接线] 门禁清单来源升级：先读 standing_orders.md
    「必须先问」段——命中该段（如「动钱」「覆盖生产文件」）的高危工具
    走 HITL 密码学两阶段（hitl_token 预留票据），其余高危工具维持协作台
    请示卡（UI 拍板链）；standing_orders 无效 → 保守回落全走旧链（凡事先问）。"""
    so_item = "%s %s" % (tool_name, _summarize_action(tool_name, args))
    cond = _so_gate_cond(tool_name, args)
    try:
        import proactive
        so = proactive.load_standing_orders()
        so_valid = so.get("valid")
        tier = (proactive.standing_orders_tier(so_item, cond)
                if so_valid else None)
        forbidden = tier == "forbid"
        require_ask = so_valid and (tier is None or tier == "require_ask")
    except Exception:
        so_valid, require_ask, forbidden, tier = False, True, False, None   # 读不到=保守回落
    if so_valid and forbidden:
        # 元规 9：禁止类不做、不问、不发卡；要放开只能老板手动改法条文件。
        # 直接拒绝（❌），不进 HITL、不 reserve、不出确认卡。
        return (
            "❌ 这条属于自主边界里的「禁止」类，按元规 9 不做、不问：\n"
            "· 工具：%s\n· 摘要：%s\n"
            "· 要放开只能由老板本人手动修改法条文件"
            "（agent_state\\standing_orders*.md），程序与界面都不会代改。"
            % (tool_name, _summarize_action(tool_name, args)))
    if so_valid and tier == "allow":
        # 老板 12-13：法条判 allow 的高危工具真放行（不弹卡不 reserve），
        # 审计痕必须留但必须脱敏——只记 工具/路径/档位/结论，内容永不落盘。
        import json as _json
        import time as _time
        try:
            _log_dir = r"F:\Orangepi_number3\_ops\logs"
            os.makedirs(_log_dir, exist_ok=True)
            rec = _audit_safe_item(tool_name, args)
            rec.update({"ts": _time.strftime("%Y-%m-%d %H:%M:%S"),
                        "tier": "allow", "action": "放行(allow)"})
            line = _json.dumps(rec, ensure_ascii=False)
            if len(line) > 300:
                line = line[:297] + "..."
            with open(os.path.join(_log_dir, "gate_allow_audit.jsonl"), "a",
                      encoding="utf-8") as _f:
                _f.write(line + "\n")
        except Exception as e:
            print(f"⚠️ [gate] 放行 JSONL 留痕失败（不拦截，照常执行）: {e}")
        try:
            safe = _audit_safe_item(tool_name, args)
            import hitl as _hitl
            _hitl.get_audit().record("高危门禁放行(allow)",
                                     "%s path=%s" % (safe["tool"], safe["path"][:100]),
                                     "allow", "档位=allow，工具照常执行")
        except ImportError:
            pass   # 源码树运行无 hitl 模块（打包环境有）；JSONL 已留痕
        except Exception as e:
            print(f"⚠️ [gate] 放行审计库写入失败（不拦截）: {e}")
        return None
    if so_valid and require_ask:
        # 架构 6.4：高危物理熔断走 HITL 密码学票据（两阶段+非对称验签），
        # 「用租约/请示卡代替票据」视为破坏熔断——预留即上锁不执行。
        try:
            import hitl_token  # noqa: F401  预留经 _hitl_manager() 单例消费
            mgr = _hitl_manager()
            sess = mgr.reserve(tool_name, args or {}, "console")
            if sess is not None:
                _HITL_PENDING[sess.nonce] = {"tool": tool_name,
                                             "args": args or {},
                                             "sess": sess}
                # 批118：挑战材料随请示卡下发（手机端 libsodium 签名需要
                # nonce+票据字节，不然手机想签也没原料）——ticket_b64 是
                # 验签原文的五元组规范序列化，手机照字节签即可。
                import base64 as _b64
                ticket_b64 = _b64.b64encode(sess._ticket_bytes()).decode("ascii")
                nonce_hex = sess.nonce.hex()
                # 阶段3：授权请求 ntfy 推送（文案只写「小橘需要授权·目标末级名」，
                # 参数原文/命令绝不进 payload——脱敏红线同 ntfy_push §5.2）。
                try:
                    import ntfy_push
                    _tgt = ""
                    for _k, _v in (args or {}).items():
                        if isinstance(_v, str) and any(
                                _t in _k.lower() for _t in (
                                    "path", "dir", "file", "target", "folder")):
                            _parts = [p for p in _v.replace("\\", "/").split("/")
                                      if p]
                            _tgt = (_parts[-1] if _parts else "")[:40]
                            break
                    ntfy_push.forward("hitl_pending",
                                      {"tool": tool_name, "target": _tgt})
                except Exception as _ntfy_err:
                    print(f"⚠️ [hitl] 授权请求推送失败（不阻断）: {_ntfy_err}")
                return (
                    "⏸️ 高危操作已按自主边界（standing_orders「必须先问」）"
                    "挂起，等待老板在手机端确认：\n"
                    "· 工具：%s\n· 摘要：%s\n"
                    "· 挑战 nonce 已签发（10 分钟内有效，超时自动取消）\n"
                    "· [HITL:nonce=%s]\n· [HITL:ticket=%s]\n"
                    "· 确认后此任务自动继续；无需重发指令。"
                    % (tool_name, _summarize_action(tool_name, args),
                       nonce_hex, ticket_b64))
        except Exception as e:
            print(f"⚠️ [hitl] 票据预留失败，回落协作台请示卡: {e}")
    if not os.environ.get("XIAOJU3_TEST_MODE"):
        try:
            import collab_hub
            collab_hub.get_hub().emit_hitl_request(
                f"@老板 ⚠️ 高危操作请示：{tool_name}"
                f"（{_summarize_action(tool_name, args)}）。"
                f"已挂起未执行；批准后请重发指令。")
        except Exception as e:   # 推卡失败不阻断拍板门（文案兜底）
            print(f"⚠️ [risk_class] 请示卡推送失败: {e}")
    return (f"⏸️ 高危操作需老板拍板：{tool_name}。已在协作台发请示卡，"
            f"老板批准后请重发指令（或携带二次确认凭据 confirmed）。")


# HITL 预留会话簿（批111）：nonce -> {tool, args, sess}——确认后由
# dashboard /api/hitl/confirm → execute 续链（本次只建预留不执行）。
_HITL_PENDING = {}
_HITL_MGR = None


def _hitl_manager():
    """HITL 会话簿单例（pubkeys 走 agent_state/hitl_pubkeys.json）。"""
    global _HITL_MGR
    if _HITL_MGR is None:
        import hitl_token
        _HITL_MGR = hitl_token.HitlManager()
    return _HITL_MGR


def hitl_confirm_and_execute(nonce, signature_b64, device_id=None):
    """批112 HITL 闭环续链：验签确认 → 单向门执行。

    返回 (state, msg, tool, args)。state 取 hitl_token 常量
    （CONFIRMED/EXECUTED/DENY/TAMPER/REPLAY/EXPIRED）。只有 EXECUTED
    才代表"老板确认且票据已消费"，调用方据此放行真正的高危动作。"""
    import hitl_token
    mgr = _hitl_manager()
    st, msg = mgr.confirm(nonce, signature_b64, device_id)
    entry = _HITL_PENDING.get(nonce) or {}
    tool, args = entry.get("tool"), entry.get("args")
    if st != hitl_token.CONFIRMED:
        return st, msg, tool, args
    st2, msg2 = mgr.execute(nonce)
    if st2 != hitl_token.EXECUTED:
        return st2, msg2, tool, args
    _HITL_PENDING.pop(nonce, None)   # 已消费，出簿
    return st2, msg2, tool, args


def hitl_register_pubkey(device_id, public_key_b64):
    """批112 手机配对注册公钥（老板端确认凭据的信任锚）。
    落表=当前管理器同一 pubkeys 文件，保证 confirm 端可读。"""
    import hitl_token
    path = _hitl_manager()._pubkeys_path
    return hitl_token.register_pubkey(device_id, public_key_b64, path=path)

# 权限门禁拒绝文案（统一口径：❌ 开头 + 原因 + 升级引导）
_DENY_LV2 = ("❌ 安全拒绝：当前权限不足，该操作需要 Lv.2（普通用户）权限。"
             "请先 /register <密码> 注册升级。")
_DENY_LV3 = ("❌ 安全拒绝：当前权限不足，该操作需要 Lv.3（代码编写者）权限。"
             "请先 /coder_auth <动态密码> 升级。")
# （2026-09-30 用户指令）原 write_file 逐次动态密码拒绝文案 _DENY_LV3_OPERATION
# 已随门禁一并移除：Lv.3 等级门禁保留，已是 Lv.3 直接写入；permission 层
# lv3_operation_ok / open_operation_window（/sudo）API 保留、仅 tools 层不再强制。
_DENY_LV2_NORMAL_DEVICE = ("❌ 安全拒绝：当前权限不足，控制安全家居设备需要 "
                           "Lv.3（代码编写者）权限。请先 /coder_auth <动态密码> 升级。")
_DENY_LV4_DANGER_DEVICE = ("❌ 安全拒绝：{entity} 属高危设备（门锁/燃气等），"
                           "控制它需要 Lv.4（主人级）权限。请联系主人完成"
                           "双因子认证后升级，或改由主人亲自操作。")
# （2026-10-02 权限重构：操作级双因子已删除——Lv.4 等级即放行，提权路径
# 只剩 /lv4_auth 授权级验证；本常量保留供既有测试引用，生产路径不再使用）
_DENY_LV4_MFA = ("❌ 安全拒绝：该操作需 Lv.4 双因子认证（动态密码 + 生物认证）"
                 "全部通过，当前认证未通过。")
_DENY_LV4_ADB = ("❌ 安全拒绝：当前权限不足，ADB 手机接管全套需要 "
                 "Lv.4（主人级）权限。请先 /lv4_auth confirm <动态密码> 授权。")
# 遗忘权专属 Lv.3 拒绝文案（2026-11-28 秘书令）：老板打「忘掉 X」被拒时必须
# 看见人话升级指引；单工具定制出口在 execute_tool 等级门（forget_memory 分支），
# 全局 _DENY_LV4_ADB 一字不动——其它 Lv.4 工具不受影响。
_FORGET_DENY_LV3 = ("🔒 删记忆要主人权限（Lv.4），你是 Lv.3。"
                    "先把身份升到 Lv.4 再删，删完会自动落回 Lv.3。")
_DENY_LV4_SYSTEM = ("❌ 安全拒绝：当前权限不足，装卸系统组件需要 "
                    "Lv.4（主人级）权限。请先 /lv4_auth confirm <动态密码> 授权。")

# （2026-09-30 用户指令）视觉回退的"（如持续失败，请检查 .env ...）"指引行
# 已整段删除：vision_tools 返回什么聊天框就收什么，一字不多（指引文案由
# vision_tools 收口为极简串，排查信息只进控制台日志）。

# 视觉未配置短路文案（用户指令 2026-09-30）：VISION_MODEL / VISION_KEY 任一
# 未配置（None 或空串按 falsy/truthy 判定）时，ui_tap_element 回退前直接
# 返回此文案，绝不调用 vision_tap_element（ADB 截图与网络请求全部避免）。
# ---- 🛬 关机专线（2026-11-28 老板批复二）：双步确认，与全局 HITL 解耦 ----
# 老板红线：全局 HITL 绝不许升 Lv.4；关机做专用工具 + 单独校验「双步确认」，
# 不管它是不是高危操作。故本工具不进 risk_class=high 全局请示卡路径，
# 等级门只用 Lv.3（生产主人即 Lv.3），两步确认在本工具内闭环：
#   第 1 步（不带 confirm_token）：只签待确认标记（2026-11-29 老板拍板
#     去码：码由工具生成又塞回用户手里无验证价值；真防呆=下面三闸），
#     60 秒过期、只能用一次、新发起覆盖旧发起，此时绝不真关；
#   第 2 步（带 confirm_token=「确认关机」）：校验待确认/未过期/未用过 →
#     shutdown /s /t 10（留 10 秒反悔窗口，命令行 shutdown /a 可撤销）。
# 秘书 2026-11-28 审查打回补两道闸（都是安全洞，不是风格）：
#   A. 挂机保护（最高红线）：第 1 步先探雷电模拟器进程（dnplayer.exe /
#      Ld9BoxHeadless.exe），在跑就明说「挂着明日方舟，关机=中断挂机」，
#      第 2 步确认词必须带「中断挂机」，没带就拒；
#   B. 防模型同轮自证：确认码只对「隔了一条主人新消息」的确认生效——
#      用户轮次计数器 _user_turn_seq 由 brain.smart_ask 入口每条真实用户
#      消息 +1（全通道唯一入口），签发时记 issued_turn，确认时必须
#      _user_turn_seq > issued_turn，同轮复用一律拒绝（负向实验锚死）。
# 每一步都写审计事件（agent_state/agent_events.jsonl，category=system，
# target=shutdown_pc）；校验失败一律拒绝并留审计，绝不放行。
_SHUTDOWN_TTL_S = 60
_shutdown_pending = {"token": None, "expires": None,
                     "issued_turn": 0, "emu_running": False}
_user_turn_seq = 0                # 用户轮次计数（note_user_turn 累加）
_LDN_EMU_PROCS = ("dnplayer.exe", "ld9boxheadless.exe")   # 雷电挂机进程


def note_user_turn():
    """用户轮次计数 +1（每条真实用户消息一次）。由 brain.smart_ask 入口
    调用（全通道问答唯一入口）——关机专线「必须隔主人新消息」闸的依据。"""
    global _user_turn_seq
    _user_turn_seq += 1


def _ldn_emu_running():
    """雷电模拟器进程探测（tasklist 全表一次，大小写不敏感）；探测失败
    按「没在跑」处理——探测挂了不挡主人的关机权，但第 1 步提醒随之缺失。"""
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, timeout=8)
        names = (r.stdout or "").lower()
        return any(p in names for p in _LDN_EMU_PROCS)
    except Exception:
        return False


def _shutdown_audit(result, details):
    """关机专线审计（agent_events.jsonl，口径同 hitl_token._log_event；
    失败静默零抛出——审计绝不影响主链）。"""
    try:
        entry = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "level": "WARN", "category": "system",
                 "action": "shutdown_pc", "target": "shutdown_pc",
                 "result": result, "details": details}
        os.makedirs(AGENT_STATE_DIR, exist_ok=True)
        with open(os.path.join(AGENT_STATE_DIR, "agent_events.jsonl"),
                  "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _shutdown_pc_now():
    """真实关机执行体（测试 patch 位）：Windows 原生 shutdown /s /t 10。"""
    try:
        return subprocess.call(["shutdown", "/s", "/t", "10"]) == 0
    except Exception:
        return False


def tool_shutdown_pc(args, permission_manager=None, credentials=None, ctx=None):
    """关机专线 handler（域包协议签名，tool_registry.TOOL_MANIFEST 登记）。
    双步确认 + 挂机保护 + 防同轮自证，实现与红线口径见上方注释块；
    任何校验失败都拒绝并留审计。"""
    from datetime import datetime as _dt, timedelta as _td
    now = _dt.now()
    token_in = str((args or {}).get("confirm_token") or "").strip()
    if token_in:
        # ---- 第 2 步：确认（先验后关；同码第二次必拒——用后即焚）----
        tok = _shutdown_pending.get("token")
        if not tok or tok not in token_in:
            _shutdown_audit("reject", "无待确认关机（未发起或已用过）")
            return ("❌ 现在没有待确认的关机。请先发「关机」发起，"
                    "再回「确认关机」。")
        if _user_turn_seq <= int(_shutdown_pending.get("issued_turn") or 0):
            # 防模型同轮自证：码没隔过主人的新消息，一票拒（秘书 2026-11-28 打回②）
            _shutdown_audit("reject", "同轮自证：确认未隔主人新消息")
            return ("❌ 确认必须来自主人的新一条消息。请主人直接回复"
                    "「确认关机」，模型不得代为确认。")
        exp = _shutdown_pending.get("expires")
        if exp is None or now > exp:
            _shutdown_pending["token"] = None
            _shutdown_pending["expires"] = None
            _shutdown_audit("reject", "确认已过期（60 秒时效）")
            return "❌ 确认已过期（60 秒时效）。请重新发起关机。"
        if _shutdown_pending.get("emu_running") and "中断挂机" not in token_in:
            # 挂机保护：主人确认词必须亲口带上「中断挂机」（秘书打回①）
            _shutdown_audit("reject", "挂机保护：确认词缺「中断挂机」")
            return ("❌ 检测到明日方舟挂机中：关机=中断挂机。确认必须带上"
                    "「中断挂机」四个字（例如「确认关机 中断挂机」）。")
        _shutdown_pending["token"] = None       # 用后即焚：同码第二次必拒
        _shutdown_pending["expires"] = None
        _shutdown_pending["issued_turn"] = 0
        _shutdown_audit("confirm_accepted",
                        "双步确认通过（主人新消息+挂机词校验），下达关机指令")
        ok = _shutdown_pc_now()
        _shutdown_audit("executed" if ok else "execute_failed",
                        "shutdown /s /t 10 已下达" if ok
                        else "shutdown 指令返回失败")
        if ok:
            return ("🛬 关机指令已下达（10 秒后关机；这 10 秒内在命令行"
                    "执行 shutdown /a 可反悔）。")
        return "❌ 关机指令下发失败（系统返回非零），机器未被关闭。"
    # ---- 第 1 步：发起（绝不真关）----
    emu = _ldn_emu_running()
    _shutdown_pending["token"] = "确认关机"   # 待确认标记（去码：真防呆=
    #   轮次闸隔主人新消息 + 挂机词 + 60 秒时效 + 用后即焚，码本身无价值）
    _shutdown_pending["expires"] = now + _td(seconds=_SHUTDOWN_TTL_S)
    _shutdown_pending["issued_turn"] = _user_turn_seq
    _shutdown_pending["emu_running"] = emu
    _shutdown_audit("initiated",
                    "进入待确认（60 秒有效；未执行关机；雷电挂机=%s）"
                    % ("在跑" if emu else "未检出"))
    if emu:
        return ("⚠️ 要关电脑。注意：检测到雷电模拟器在跑——你现在挂着"
                "明日方舟，关机等于中断挂机。确认请在**新一条消息**里回复"
                "「确认关机 中断挂机」（60 秒内有效，过期请重新发起）。"
                "未确认绝不会关机。")
    return ("⚠️ 要关电脑。确认请在**新一条消息**里回复「确认关机」"
            "（60 秒内有效，过期请重新发起）。未确认绝不会关机；确认后"
            "会留 10 秒反悔窗（命令行 shutdown /a 可撤销）。")


def tool_forget_memory(args, permission_manager=None, credentials=None, ctx=None):
    """遗忘权唯一入口（2026-11-28 老板批 MVP；Lv.4 主人级 + 双步确认——
    permission.py「读私有记忆」即 Lv.4，删比读更重；Lv.3 家里人一律拒，
    生产默认 Lv.3，主人临时升 Lv.4（TOTP 一次）删完自动落回）。
    三步 tool 协议：
      action=search  keyword → 只读候选清单（≤10 条、摘要前 30 字）；
      action=arm     memory_id → 复述全文，等主人新消息回「确认删除」
                     （60 秒/一次性/隔主人新消息，复用 _user_turn_seq
                     轮次闸防模型自证）；
      action=confirm confirm_token「确认删除」（memory_id 可省，自动取
                     待确认槽）→ 冷备 → SQL 单条删 → 墓碑 + 审计。
    红线与六步铁律见 agent_state/memory_forget.py 模块头；绝不调
    Hindsight 删除接口（会清空整库），Hindsight 侧只标记不再召回。"""
    try:
        from agent_state import memory_forget as _mf
    except Exception as e:
        return "❌ 遗忘权模块不可用: %s" % e
    a = args or {}
    action = str(a.get("action") or "search").strip().lower()
    if action == "search":
        kw = str(a.get("keyword") or "").strip()
        if not kw:
            return "❌ 要给关键词，例如：忘掉「香菜」。查到候选后再选号删除。"
        cands = _mf.search_candidates(kw)
        if not cands:
            return "没找到含「%s」的记忆，可能是关键词不对。没找到就不删，不瞎删。" % kw
        lines = ["找到 %d 条候选。一次只能删一条，回复「删 <编号>」选择：" % len(cands)]
        for c in cands:
            lines.append("%s. [%s] %s（%s）"
                         % (c["id"], c["category"] or "未分类",
                            c["summary"], c["timestamp"]))
        return "\n".join(lines)
    if action == "arm":
        try:
            mid = int(a.get("memory_id") or 0)
        except (TypeError, ValueError):
            return "❌ 编号要是数字。先用 search 查候选。"
        ok, text = _mf.arm(mid, issued_turn=_user_turn_seq)
        return text
    if action == "confirm":
        try:
            mid = int(a.get("memory_id") or 0)
        except (TypeError, ValueError):
            return "❌ 编号要是数字。先用 search 查候选。"
        ok, text = _mf.confirm_and_forget(mid, a.get("confirm_token"),
                                          _user_turn_seq)
        return text
    return "❌ 未知 action（只支持 search / arm / confirm）"


_DENY_VISION_UNCONFIGURED = "❌ 未配置视觉模型，无法执行点击"

def _level_at_least(permission_manager, min_level, fallback_capability):
    """等级数值门禁（§7 继承语义：level >= 门槛即通过）。

    优先按数值等级判定（level_value() >= min_level，语义等价于
    "if level < 门槛: 拒绝"），不受 ACTION_LEVELS 能力键覆盖度影响。
    旧病灶：权限表缺键/改名时 has_permission 对未知键一律 False
    （fail-closed），会把 Lv.3/Lv.4 也拦在普通设备门外（用户报告的
    "Lv.3 控制普通设备被要求升级"根因）。manager 未暴露数值接口时
    回退能力键 has_permission（向后兼容旧式 manager）。
    """
    level_value = getattr(permission_manager, "level_value", None)
    if callable(level_value):
        try:
            return level_value() >= min_level
        except Exception:
            pass
    return permission_manager.has_permission(fallback_capability)


# ==================== 最近设备操作记录（上下文记忆 / 指代消解） ====================

# 记录文件：agent_state/recent_actions.json（基于 xiaoju3.AGENT_STATE_DIR，
# env AGENT_STATE_DIR 可覆盖；测试经 patch tools.RECENT_ACTIONS_FILE 注入
# tmp 目录，绝不触碰真实隔离区数据）
RECENT_ACTIONS_FILE = os.path.join(AGENT_STATE_DIR, "recent_actions.json")

# 只保留最近 5 条（新事件追加在后，超出裁掉最旧）
RECENT_ACTIONS_LIMIT = 5

# 设备操作类工具（写入型，执行成功才记录）；读取类如 adb_screenshot 不算
ACTION_TOOLS = tool_registry.action_set()   # 登记表 is_action 字段派生（2026-10-04）

# risk_class=high 集合（第一期 P1-2 风险分级拍板门；缺省 low 走旁路）
_HIGH_RISK_TOOLS = tool_registry.risk_high_set()


def refresh_derived():
    """插件总线（#312）派生刷新：重绑六个模块级派生常量（合并视图生效）。

    插件 load/unload 后由 plugin_loader 统一调用——TOOL_WHITELIST/
    DANGER_TOOLS/_LV2/_LV3/_LV4/ACTION_TOOLS 全部按 tool_registry 现算
    重绑（内置基线不变，插件条目进出反映到门禁集合）。消费方注意：
    from-import 快照（brain 旧形态）不会自动更新——消费口必须属性访问
    tools.X 或直调 tool_registry 派生函数。"""
    global TOOL_WHITELIST, DANGER_TOOLS, _LV2_TOOLS, _LV3_TOOLS, _LV4_TOOLS
    global ACTION_TOOLS, _HIGH_RISK_TOOLS
    TOOL_WHITELIST = tool_registry.whitelist_names()
    DANGER_TOOLS = tool_registry.danger_set()
    _LV2_TOOLS = tool_registry.level_set(2)
    _LV3_TOOLS = tool_registry.level_set(3)
    _LV4_TOOLS = tool_registry.level_set(4)
    ACTION_TOOLS = tool_registry.action_set()
    _HIGH_RISK_TOOLS = tool_registry.risk_high_set()


def _summarize_action(tool_name, args):
    """紧凑中文摘要，如 "control_ha_device: light.living → turn_on"。"""
    args = args or {}
    if tool_name == "control_ha_device":
        return (f"control_ha_device: {args.get('entity_id', '?')} → "
                f"{args.get('action', '?')}")
    if tool_name == "adb_tap":
        return f"adb_tap: 点击 ({args.get('x')}, {args.get('y')})"
    if tool_name == "adb_swipe":
        return (f"adb_swipe: 从 ({args.get('x1')},{args.get('y1')}) 滑到 "
                f"({args.get('x2')},{args.get('y2')})")
    return f"{tool_name}: {args}"


def record_recent_action(tool_name, args, filepath=None):
    """成功设备操作落盘（上下文记忆）：追加 1 条 {ts, tool, detail}，
    只保留最近 RECENT_ACTIONS_LIMIT 条。

    铁律：记录器任何异常（磁盘/权限/JSON 损坏）一律吞掉并打印警告，
    绝不影响工具返回值；文件损坏时重置为空表重建；写入经临时文件 +
    os.replace 原子替换，不留半截文件。
    """
    path = filepath or RECENT_ACTIONS_FILE
    try:
        entries = []
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, list):
                    entries = [e for e in loaded if isinstance(e, dict)]
            except Exception:
                entries = []   # JSON 损坏 → 重置空表重建
                print(f"⚠️ 设备操作记录文件损坏，已重置重建: {path}")
        entries.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "tool": tool_name,
                        "detail": _summarize_action(tool_name, args)})
        if len(entries) > RECENT_ACTIONS_LIMIT:
            entries = entries[-RECENT_ACTIONS_LIMIT:]
        dirpath = os.path.dirname(path)
        if dirpath:
            os.makedirs(dirpath, exist_ok=True)
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception as e:
        print(f"⚠️ 记录设备操作失败（不影响工具执行）: {e}")


def get_recent_actions(filepath=None, limit=RECENT_ACTIONS_LIMIT):
    """读取最近设备操作记录（上下文注入用）：缺失/损坏/异常一律返回 []，
    绝不让记忆读取影响主链路。"""
    path = filepath or RECENT_ACTIONS_FILE
    try:
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if not isinstance(loaded, list):
            return []
        return [e for e in loaded if isinstance(e, dict)][-limit:]
    except Exception as e:
        print(f"⚠️ 读取设备操作记录失败: {e}")
        return []


# （_is_in_workspace 已迁 file_tools 域包并经顶部 re-export 兼容——P0）


def _run_extract_job(url):
    """待办提取后台线程体（方案 A）：结果只进 todos 库与 _LAST_JOB，
    受理回复早已发出；线程内任何异常仅落日志，不影响已完成应答。"""
    try:
        result = todo_extractor.extract_todos_from_url_sync(url)
        if result.get("empty_page"):
            # #262：失效/空内容页（extractor 跳过提炼直接标记），日志明确
            # 留痕，不伪装成正常完成
            print(f"⚠️ [待办提取] 链接已失效或内容为空: {url}")
        print(f"✅ [待办提取] 完成: {url} "
              f"新增 {result.get('inserted', 0)} 条（跳过 {result.get('skipped', 0)}）")
    except Exception as e:
        print(f"⚠️ [待办提取] 后台报错: {e}")


# （_is_private_state_path / _deny_private 已迁 file_tools 域包并经顶部
#  re-export 兼容——P0；write_file 的 #297 硬门辅助 _extract_totp_candidates
#  / _audit_tool_gate 同随域包，文件尾部旧定义已删）




def _ha_entity_is_dangerous(args):
    """【乙方案】家电高危门豁免判定（老板 2026-11-29）：control_ha_device
    仅普通实体（灯/插座等六类安全 domain）免确认卡，危险实体照卡。
    复用 home_tools.is_dangerous_entity 单一事实源（不造第二套标准）；
    entity_id 缺失/非字符串/分类器异常一律按危险处理（fail-closed）。"""
    entity_id = (args or {}).get("entity_id")
    if not isinstance(entity_id, str) or not entity_id.strip():
        return True
    try:
        import home_tools
        return bool(home_tools.is_dangerous_entity(entity_id))
    except Exception as e:
        print(f"⚠️ [ha_exempt] 危险实体分类失败，按危险处理: {e}")
        return True


def execute_tool(tool_name, args, permission_manager, credentials=None):
    """唯一工具入口（向后兼容扩展）：credentials=None 时按无凭据处理。

    credentials 可选键：{"totp": 动态密码, "biometric": 生物认证凭据,
    "confirmed": 二次确认标记(True)}。

    #297 注入缓解硬门（2026-10-13 拍板）：credentials 附加键
    "memory_context"=True（本轮上下文含 <memory_data> 围栏，brain 调用
    点经 _memory_fence_active 注入）时，write_file 覆盖已有文件需
    credentials["user_message"] 携带有效 TOTP 码——授权信号只认用户
    设备生成的动态码（注入者不可伪造），不认上下文文本（可伪造）。
    """
    credentials = credentials or {}

    # ---- 🚨 紧急熔断总闸（第一期 P2，2026-11-04 老板令）----
    # 熔断中：带副作用的执行器（ACTION_TOOLS）全部拒绝，只留本地
    # 对话与查询类工具。最高优先级（先于一切等级/风险门——紧急场景
    # 宁可全静默）。复位走控制台"解除熔断"（emergency_fuse.reset）。
    if tool_name in ACTION_TOOLS and emergency_fuse.tripped():
        return ("🚨 紧急熔断中：工具执行已被老板一键切断（只留本地对话）。"
                "请老板在网页控制台点「解除熔断」后重试。")

    # ---- 风险分级拍板门（第一期 P1-2；2026-11-28 老板令与等级解耦）----
    # risk_class=high 的工具在无二次确认凭据（confirmed）时无条件挂起：
    # 发协作台请示卡（HITL）+ 返回待拍板文案。门放一切等级门之前、与系统
    # 等级无关（Lv.1 也照拦）——旧写法把触发条件绑死「Lv.4 或 system_manage
    # 权限」，生产 Lv.3 两者皆不满足，write_file 等高危工具曾不弹卡直执
    # （2026-11-28 秘书实抓的安全窟窿，老板令即日修复）。confirmed 放行后
    # 仍要过下方等级门（确认≠提权）；缺省 low 工具零感知（旁路设计）。
    if tool_name in _HIGH_RISK_TOOLS and \
            not credentials.get("confirmed"):
        # 【乙方案】（老板 2026-11-29 拍板）：家电普通实体免确认——复用
        # home_tools.is_dangerous_entity 单一事实源，危险实体（锁/燃气/
        # 自定义清单）与无法安全分类的形态仍挂卡。免确认不提权：
        # Lv.1/Lv.2 仍被下方等级门拒绝。
        if tool_name == "control_ha_device" and \
                not _ha_entity_is_dangerous(args):
            pass   # 免卡直入下方等级门
        else:
            return _deny_high_risk(tool_name, args)

    # （memory_context / user_message 的解析已随 write_file 迁 file_tools
    #  域包——域包 handler 经 ctx 收到完整 credentials 自行解析，P0）
    try:
        # ---- Lv.2 门槛：read_file / list_files（§7 新口径） ----
        # 等级数值门禁（level >= 2 即通过），不受权限表能力键覆盖度影响。
        if tool_name in _LV2_TOOLS and \
                not _level_at_least(permission_manager, 2, "read_file"):
            return _DENY_LV2
        # ---- Lv.3 门槛：write_file（唯一 Lv.3 工具）----
        # 免逐次动态密码（用户指令 2026-09-30）：等级数值 >= 3 即直接放行，
        # 无任何动态密码校验，不调用 lv3_operation_ok（/sudo 窗口与 totp
        # 凭据 API 保留，用户仍可主动开窗，但工具门禁不再依赖它）。
        # 采用等级数值判定同时免疫旧病灶：权限表缺键时 has_permission
        # fail-closed 会把 Lv.3/Lv.4 一并拦下（见 _level_at_least docstring）。
        # 【2026-10-08 修注释】本段旧注释曾误列 adb_tap/adb_swipe/
        # ui_tap_element 为 Lv.3——三者已于 2026-10-02 升 Lv.4（走下方
        # _LV4_TOOLS 门禁，回归锁 test_lv3_adb_and_ui_now_lv4_rejected），
        # 误导性注释比无注释更危险，以 manifest 为唯一事实源。
        if tool_name in _LV3_TOOLS and \
                not _level_at_least(permission_manager, 3, "write_file"):
            return _DENY_LV3

        # 遗忘权专属 Lv.3 拒绝（2026-11-28 秘书令：人话升级指引，单工具
        # 定制出口，先于通用 Lv.4 门；全局通用文案不动）
        if tool_name == "forget_memory" and \
                not _level_at_least(permission_manager, 4, "read_private_memory"):
            return _FORGET_DENY_LV3

        # Lv.4 主人级工具门禁（2026-10-02 权限重构：ADB 全套升 Lv4；
        # send_image 为能力声明——其实际门禁在 main.py /send_image 指令）
        if tool_name in _LV4_TOOLS and \
                not _level_at_least(permission_manager, 4, "adb_full"):
            return _DENY_LV4_ADB

        # （风险分级拍板门已于 2026-11-28 老板令上移：现在位于紧急熔断
        #   总闸之后、一切等级门之前——高危集 + 无 confirmed 即无条件
        #   挂起，与系统等级无关；confirmed 放行后才轮到下方各等级门。）

        # === file 域三分支（list_files / read_file / write_file）已迁
        #     file_tools 域包（插件乐高化 P0 试点批，2026-11-05 老板拍板：
        #     试点=file / 选址=仓库根目录 / 传参=dispatch 显式 ctx）。
        #     等级集合门（Lv.2/Lv.3）仍在入口上方；沙箱/私有路径门/#297
        #     TOTP 硬门/R2 备份/门禁审计随域包走（门禁分层标准）。
        #     行为与文案逐字节等价；锚：tests/test_file_tools_migration.py
        #     + 既有 test_tools/test_injection_defense 全量回归。===

        # === read_core_memory 已迁 memory_tools 域包（P3 批 2026-11-05）===

        # === write_file 分支亦已迁 file_tools 域包（同上，P0 试点批）===

        # === get_ha_devices 已迁 ha_tools 域包（P1 批 2026-11-05；
        #     control_ha_device 留 P3 批随 domain 动态路由门整迁）===

        # === control_ha_device 已迁 ha_tools 域包（P3 批：domain 动态
        #     路由门随域包走，mock 锚经晚绑定保持 tools 命名空间生效）===

        # === ADB 三件 + 视觉两件（含 ui→vision 回退链）已迁 android_tools
        #     域包（P2 批 2026-11-05：五工具整域同迁，回退链域内闭环；
        #     外围函数/视觉配置/操作记录经晚绑定保持 tests patch 生效）===

        # === 联网搜索（Lv.1，不设限） ===
        # === web_search 已迁 web_tools 域包（P1 批 2026-11-05）===

        # === extract_todos 已迁 todo_tools 域包（P1 批 2026-11-05；
        #     后台线程受理语义与 mock 锚形态逐行随迁）===

        # === system 域两件（system_manage + restart_service）已迁
        #     system_tools 域包（P4 批 2026-11-05：pip 白名单/防注入/
        #     subprocess/Timer 自杀逐行随迁；subprocess/os/threading 经
        #     晚绑定保持 tools 命名空间 mock 锚生效）===

        # === 插件模型工具统一分派（2026-10-04 合并钩子，docs/
        #     ARCHITECTURE_BOUNDARY.md §3.3）：handler 字符串登记在
        #     tool_registry.TOOL_MANIFEST，importlib 动态解析，加载/执行
        #     失败返回中文 ❌ 串（绝不拖垮主链）——新增插件工具只登记、
        #     不改本链；spec hiddenimports 按登记表 module 字段补录。
        #     P0 试点批（2026-11-05）起 dispatch="domain" 条目（file 域
        #     三件先行）走显式 ctx 传参协议：权限管理器/凭据/工作区/
        #     状态目录经 ctx 注入域包 handler，等级集合门已在上方通过。 ===
        entry = tool_registry.find_entry(tool_name)
        if entry is not None and "handler" in entry:
            ctx = {
                tool_registry.CTX_PM: permission_manager,
                tool_registry.CTX_CRED: credentials,
                tool_registry.CTX_WORKSPACE: WORKSPACE,
                tool_registry.CTX_STATE_DIR: AGENT_STATE_DIR,
            }
            return tool_registry.dispatch_plugin_tool(tool_name, args, ctx=ctx)

        return "未知工具"
    except Exception as e:
        return f"工具执行失败: {e}"


# （#297 注入缓解硬门辅助 _extract_totp_candidates / _audit_tool_gate 已迁
#  file_tools 域包并经顶部 re-export 兼容——P0 试点批 2026-11-05）
