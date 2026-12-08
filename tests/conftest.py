"""pytest 全局夹具（三哨兵）。

1. XIAOJU3_PLUGIN_AUTOLOAD=0（2026-10-25 #312 插件总线配套）：测试环境禁用
   main 模块级插件自动装载——真机 agent_state/plugins/ 的插件会经 load_all
   污染派生常量（tools.TOOL_WHITELIST 变 17 项），打穿"内置 15 项"类语义
   断言（测试顺序依赖）。插件行为测试在 test_plugin_loader.py 内自管。
   【2026-10-28 事故教训】该哨兵曾被同日新批的 conftest 覆盖写抹掉（新批
   只写了自家开关没读原文件）→ ext_* 泄漏白名单打穿 test_brain——**改全局
   夹具前必先读原内容合并，禁止整文件覆盖**。
2. XIAOJU3_QQ_CLOUD_TAKEOVER=0（2026-10-28 多脑重组配套）：QQ 闲聊云端
   直回分支测试态强制关闭——测试进程经隔离区 .env 拿到真 DEEPSEEK_API_KEY
   会真调 DeepSeek（花钱+断言不确定）；生产无此键=默认开。
3. XIAOJU3_SUMMARY_FACTS_ENABLED=0（2026-10-28 RAG 兜底上车配套）：压缩
   摘要成功后的事实提取落库默认关——compress_context 会调 summary_facts
   写 long_term.db，测试环境必须零碰真实库；接线测试在
   test_summary_facts.py 内显式开 + 临时 base_dir 自管。
"""
import os

import pytest

os.environ.setdefault("XIAOJU3_PLUGIN_AUTOLOAD", "0")
os.environ["XIAOJU3_QQ_CLOUD_TAKEOVER"] = "0"
os.environ.setdefault("XIAOJU3_SUMMARY_FACTS_ENABLED", "0")
os.environ.setdefault("XIAOJU3_QQ_SAFE_MODE", "0")   # 保命模式测试态关——日限计数器跨测试累积会静默吞掉全部 QQ 消息

# ---------------------------------------------------------------------------
# 4. TEST_ISOLATION 环境隔离层（2026-11-04 环境隔离批）：每个键=对应生产
#    出口，值=黑洞。硬覆盖（update 非 setdefault）。
#    层位说明：MS3 批已让测试进程不读生产 .env（XIAOJU3_ENV=test → 只读
#    .env.test）。本层叠在其上，堵两条仍存在的旁路：
#    ① 父进程/shell 预置的真实 env——xiaoju3._load_env_file 与 .env.test
#       均是"已存在优先"（setdefault 语义），拦不住外来真值；
#    ② tunnel_client._load_env 自带"生产 .env 文件兜底"（自读
#       xiaoju3_data/.env，不走 xiaoju3 加载器，不认识 XIAOJU3_ENV）。
#    覆盖性断言在 tests/test_env_isolation.py：生产新增对外键而本字典
#    忘同步 → 必红。
# ---------------------------------------------------------------------------
import tempfile as _tempfile

_TEST_TMP = _tempfile.mkdtemp(prefix="xj3_test_isolation_")
TEST_ISOLATION = {
    # —— 对外 URL → 端口 1 必然拒连 ——
    "ONEBOT_API_URL": "http://127.0.0.1:1",
    "NAPCAT_API_URL": "http://127.0.0.1:1",
    "VISION_API_URL": "http://127.0.0.1:1",
    "CLOUD_URL": "http://127.0.0.1:1",
    "HA_URL": "http://127.0.0.1:1",
    "LOCAL_URL": "http://127.0.0.1:1",
    "LOCAL_PROBE_URL": "http://127.0.0.1:1",
    # 批166：嵌入端点（生产指香橙派；测试态黑洞化防真连板子）
    "XIAOJU3_OLLAMA_URL": "http://127.0.0.1:1",
    # 批171补：板端脑暴端点（生产指香橙派 /api/chat 全端点；同口径黑洞化）
    "XIAOJU3_BRAINSTORM_URL": "http://127.0.0.1:1",
    "XIAOJU3_TUNNEL_URL": "wss://127.0.0.1:1",
    "XIAOJU3_TUNNEL_LOCAL_BASE": "http://127.0.0.1:1",
    # —— token/key/secret → 假值（真值连进程都不该有） ——
    "DEEPSEEK_API_KEY": "TEST_DUMMY",
    "ONEBOT_TOKEN": "TEST_DUMMY",
    "VISION_KEY": "TEST_DUMMY",
    "HA_TOKEN": "TEST_DUMMY",
    "WEB_API_KEY": "TEST_DUMMY",
    "XIAOJU3_REGISTER_PASSWORD": "TEST_DUMMY",
    "XIAOJU3_TOTP_SECRET": "TEST_DUMMY",
    # —— 隧道身份/证书 → 测试桩（tunnel_client 生产 .env 兜底旁路的封口） ——
    "XIAOJU3_TUNNEL_ACCOUNT": "TEST-ACC",
    "XIAOJU3_TUNNEL_DEVICE_ID": "TEST-D0",
    "XIAOJU3_TUNNEL_SECRET": os.path.join(_TEST_TMP, "nonexistent_secret"),
    "XIAOJU3_TUNNEL_CAFILE": "",
    "XIAOJU3_TUNNEL_IDENTITY": os.path.join(_TEST_TMP, "nonexistent_identity.json"),
    # —— 外部行为开关 → 0（唤醒/隧道/社牛等对外出口开关） ——
    # 注意：XIAOJU3_ALLOW_PROACTIVE 不在此列——它是 waker 行为门（测试
    # 自管开关，test_waker_extreme 依赖默认放行走指纹路径），且 send_qq
    # 里 TEST_MODE=1 检查顺序在灭绝令之前（物理断发兜底不依赖它）。
    # XIAOJU3_PROACTIVE_ENABLED/_DB_PATH 同理：生产 .env 无此键（代码
    # 默认值管辖），隔离层只对真实出口键负责，不越权替 .env.test 做主。
    "XIAOJU3_WAKER_ENABLED": "0",
    "XIAOJU3_TUNNEL_ENABLED": "0",
    "XIAOJU3_SUMMARY_FACTS_ENABLED": "0",
    # #370 ntfy 手机推送：测试态物理断网（防真发 ntfy.sh 网络请求）——
    # ENABLED 硬置 0 覆盖生产 .env.test 可能吸入的 1；topic 置空双保险
    # （enabled() 要求两者齐备，任一缺即整链早退）。单测自开开关时用
    # mock.patch.dict + 全 mock _post，绝不触达真实出口。
    "XIAOJU3_NTFY_ENABLED": "0",
    "XIAOJU3_NTFY_TOPIC": "",
    # —— S2（2026-11-05）：生产 xiaoju3_data/.env 已开 RAG=1/缓冲池=1，
    #    测试态必须硬关（硬覆盖 update，非 setdefault）：
    #    ① RAG 开着会让 _inject_memory_context 的 messages 形态漂移，
    #       且测试态可能真去连 9077（黑洞/生产服务都不可控）；
    #    ② 缓冲池开着会往真实 agent_state/memory_buffer.json 写数据，
    #       污染真机记忆池。两者都不是对外出口键（不含 _URL/_KEY/
    #       TOKEN/SECRET/PASSWORD/_ENABLED），不触发 test_env_isolation
    #       的覆盖性锚；缓冲池单测内用 mock.patch.dict 显式开 + tmp 路径。
    "XIAOJU3_HINDSIGHT_RAG": "0",
    "XIAOJU3_MEMORY_BUFFER": "0",
    # —— 对外同伴/账号池 → 空 ——
    "XIAOJU3_PEERS": "",
    "XIAOJU3_SOCIAL_POOL": "",
    # —— 对外数据路径 → tmp（express 熔断账本：此前测试直写生产
    #    memory.db，跑一次套件毒化真机指纹/窗口账 24h——e8/e10 存量红根因） ——
    "XIAOJU3_BREAKER_DB_PATH": os.path.join(_TEST_TMP, "breaker_memory.db"),
    # —— 系统代理 → 剥除（2026-11-04 行为锚实测旁路：本机代理 127.0.0.1:8798
    #    连黑洞地址都代答 502——测试态全部直连，黑洞才真的是黑洞） ——
    "HTTP_PROXY": "",
    "HTTPS_PROXY": "",
    "http_proxy": "",
    "https_proxy": "",
    "NO_PROXY": "127.0.0.1,localhost",
    "no_proxy": "127.0.0.1,localhost",
    # —— P0-1 LAN 鉴权 → 测试豁免（2026-11-05 产品化加固批）：既有 dashboard
    #    测试全走 TestClient（remote_addr=127.0.0.1 回环本就免验），此键是
    #    双保险——防模块级 _LAN_AUTH 在非回环场景意外拦测试 ——
    # —— A 案 bge 微服务（2026-12-02）：测试态物理禁自动拉起（同 ollama 闸
    #    思路：单测绝不真起子进程服务；嵌入不可用路径走客户端回退）。
    #    真加载用例（test_bge_service.RealServiceLoadTests）在用例内显式
    #    置 AUTOLAUNCH=1 自担责任，不受此处影响 ——
    "XIAOJU3_BGE_SERVICE_AUTOLAUNCH": "0",
}
os.environ.update(TEST_ISOLATION)

os.environ["XIAOJU3_TEST_MODE"] = "1"   # 🔴 M2.11.11 P0 事故锁：QQ 单测真发生产 NapCat（00:34 事故）——waker/express 物理断发（隔离层之上的行为兜底闸）
os.environ["XIAOJU3_ENV"] = "test"      # 🔴 MS3 隔离批（2026-11-04）：xiaoju3._load_env_file 优先读 .env.test——测试进程不再吸入生产 ONEBOT_API_URL/令牌（架构级根因修复，TEST_MODE 哨兵之上再加一层物理隔离）


@pytest.fixture(autouse=True)
def _reset_search_rate_limit():
    """M2.11.9：搜索限流器全局状态每测试重置（防跨测试污染=30 败根因）。"""
    try:
        import search_tools
        search_tools._reset_rate_limit_for_tests()
    except (ImportError, AttributeError):
        pass   # search_tools 不在测试路径时静默跳过
    yield


# ---------------------------------------------------------------------------
# 6. 会话历史文件隔离层（批63，2026-11-10 凌晨·生产数据事故后立宪）
#    根因（秘书 audit hook 实锤）：test_dashboard.py 打 /api/chat 的用例
#    未 patch dashboard.HISTORY_FILE → api_chat / chat_stream generate →
#    _append_console_history → brain.save_memory 直写真实
#    agent_state/history_console.json（QQ 通道同病：带 127.0.0.1:1 指纹的
#    测试条目混进真实 history_qq.json）。每例自管 patch 不可靠——补一个
#    类漏一个，永远追着窟窿跑。
#    本层（autouse，通用层根治）：凡下列四模块已装载，其"历史文件路径
#    常量"一律重定向到每测试独立 tmp；用例/基类自管同名 patch 自然分层
#    覆盖（mock.patch.object 优先级高于本层，HistoryApiTestsBase 等既有
#    先例零冲突）。真实文件在本层在位期间只读不可写。
#    注意 TERMINAL_HISTORY_FILE 只是读展示端点（load_memory），一并隔离
#    防测试读生产；CLI 写端 xiaoju3.CLI_MEMORY_FILE 同口径。
#    豁免：标 `@pytest.mark.no_history_isolation` 的用例不重定向（仅供
#    纯路径契约锚这类"只读常量形态、零写盘"的测试使用；任何会写盘的
#    用例禁用本标记）。
#    ⚠️ 残余风险（2026-11-10 秘书验收指正，勿当"已完全封死"引用）：本
#    fixture 在 setup 期查 sys.modules——若某用例在本 fixture 之后才
#    lazy import xiaoju3_dashboard / main / xiaoju3，其常量不在装载面，
#    仍是真实路径。当前套件无此形态（三模块均被 conftest 早于用例的
#    收集链装载），但新增测试若引入"用例内才首import"的形态，必须显式
#    自管 patch，不得依赖本层。
# ---------------------------------------------------------------------------
def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "no_history_isolation: 跳过会话历史文件隔离（仅限只读路径契约锚）")


@pytest.fixture(autouse=True)
def _isolate_history_files(request, tmp_path):
    if request.node.get_closest_marker("no_history_isolation"):
        yield
        return
    import sys as _sys
    from unittest import mock as _mock

    targets = {
        ("xiaoju3_dashboard", "HISTORY_FILE"): "history_console.json",
        ("xiaoju3_dashboard", "TERMINAL_HISTORY_FILE"): "history_terminal.json",
        ("main", "MEMORY_FILE_WEB"): "history_web.json",
        ("main", "MEMORY_FILE_QQ"): "history_qq.json",
        ("xiaoju3", "CLI_MEMORY_FILE"): "history_terminal.json",
    }
    patchers = []
    for (mod_name, attr), fname in targets.items():
        mod = _sys.modules.get(mod_name)
        if mod is None or not hasattr(mod, attr):
            continue   # 未装载的模块零动作（绝不为本层强行 import 生产模块）
        patchers.append(_mock.patch.object(
            mod, attr, str(tmp_path / fname)))
    for p in patchers:
        p.start()
    try:
        yield
    finally:
        for p in patchers:
            p.stop()


# ---------------------------------------------------------------------------
# 5. pytest 临时目录归位（2026-11-05 老板令：safe-delete 钩子拦截根治）
#    根因：系统 Temp 下 pytest-of-Xun/garbage-* 累积了 285 个文件，pytest
#    每轮启动会批量 rmtree 清理历史 garbage，触发本机 safe-delete 钩子
#    （单轮 >50 文件阈值）→ session 收尾崩、汇总行写不出、退出码 1，
#    用例本身全绿也被误判成"跑挂了"。
#    做法：每轮分配项目内唯一 basetemp（_dev/ 已 gitignore），pytest 只
#    mkdir 不删历史，彻底绕开系统 Temp 的 garbage 清理；汇总行与退出码
#    恢复正常。目录带时间戳+pid 保证唯一——显式 basetemp 若已存在会被
#    pytest 先 rmtree，唯一路径才不会重新踩同一个钩子。
# ---------------------------------------------------------------------------
def pytest_configure(config):
    import os as _os
    import time as _time
    if config.getoption("basetemp", default=None) is not None:
        return   # 调用方显式指定（调试/CI）时不越权改写
    root = _os.path.join(
        _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
        "_dev", "tmp", "pytest")
    # pytest 对显式 basetemp 只调用 basetemp.mkdir()（不建父目录）——父目录
    # 缺失时每个 tmp_path 用例都抛 FileNotFoundError(WinError 3)，实测 177
    # 连坐。必须在此预建父级；唯一子目录仍由 pytest 自己创建，避免它
    # 反过来 rmtree 已存在的目录。
    _os.makedirs(root, exist_ok=True)
    config.option.basetemp = _os.path.join(
        root, "%s-%d" % (_time.strftime("%Y%m%d-%H%M%S"), _os.getpid()))


# ---------------------------------------------------------------------------
# 7. 凭据管理器隔离层（#373 secret 渠道批，2026-11-10）：解析链凭据管理器级
#    探测（tunnel_client.resolve_master_secret_path → secret_vault.has_credential
#    → CredReadW）测试态必须零碰真实系统凭据库——真机若已灌入
#    xiaoju3/relay/master_secret，hermetic 路径解析测试会被真凭据命中（违反
#    「测试绝不真读写本机凭据管理器」铁律）。autouse 全局屏蔽：把运行时开关
#    XIAOJU3_TUNNEL_SECRET_VAULT 硬置空串（生产环境无此键=探测照常，仅测试
#    进程受影响）；vault 单测自管 monkeypatch.setenv("...","1") 自然分层覆盖
#    （mock 优先级高于本层，同历史隔离层先例）。
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _isolate_secret_vault():
    from unittest import mock as _mock
    patcher = _mock.patch.dict(os.environ, {"XIAOJU3_TUNNEL_SECRET_VAULT": ""})
    patcher.start()
    try:
        yield
    finally:
        patcher.stop()


# ---------------------------------------------------------------------------
# 7. R2-1 本机会话令牌门：测试态默认关闭（M5.5，2026-11-10 秘书红队修复批）
#    令牌门只对「回环 + 敏感端点」生效；既有 200+ 历史用例都从回环直发请求、
#    不带令牌，默认关闭避免把安全门测试化。专用锚在 tests/test_m55_security.py
#    （用 token_mode fixture 显式启用后再断言 403/200 两态）。
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _disable_local_token_gate():
    try:
        import xiaoju3_dashboard as _dash
    except Exception:
        yield
        return
    old = dict(_dash._LOCAL_TOKEN_CACHE)
    _dash._LOCAL_TOKEN_CACHE.update({"tried": True, "token": None})
    try:
        yield
    finally:
        _dash._LOCAL_TOKEN_CACHE.clear()
        _dash._LOCAL_TOKEN_CACHE.update(old)


# ---------------------------------------------------------------------------
# 7. TEMP/TMP 迁移（批83 老板令）：C 盘被 %TEMP% tmp 目录反复撑爆（秘书实测
#    剩余 0 字节）——测试进程临时目录强制指向 F:\Temp。注意 tempfile 在
#    import 时缓存 tempdir，必须先置 None 再设 env 才生效（秘书交班坑）。
#    仅测试进程生效（conftest 只进 pytest），不碰系统级环境变量。
# ---------------------------------------------------------------------------
import os as _os
import tempfile as _tempfile2

_F_TEMP = _os.path.join('F:' + _os.sep, 'Temp')
try:
    _os.makedirs(_F_TEMP, exist_ok=True)
except OSError:
    _F_TEMP = None   # F 盘异常时保持系统缺省（绝不因迁移炸测试）
if _F_TEMP:
    _tempfile2.tempdir = None          # 先清缓存
    _os.environ['TMP'] = _F_TEMP       # 再设 env（子进程继承）
    _os.environ['TEMP'] = _F_TEMP
    _tempfile2.tempdir = _F_TEMP       # 显式落定（防再次缓存漂移）


# ---------------------------------------------------------------------------
# 8. _PROD_ENV 类真身配置兜底隔离（#377 机箱内聚，批88）：collab_hub 与
#    tunnel_client 的 _load_env 都会兜底读生产 xiaoju3_data/.env（真身
#    配置打穿测试——test_disabled_by_default 实锤在案）。autouse 钉两
#    模块常量到 tmp 不存在文件（读失败=空兜底，测试态零生产吸入）；
#    用例自管同名 patch 自然分层覆盖（历史隔离层同款纪律）。
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _isolate_prod_env_readers(tmp_path):
    import sys as _sys
    from unittest import mock as _mock

    missing = str(tmp_path / "no_such_prod.env")
    patchers = []
    for mod_name in ("collab_hub", "tunnel_client"):
        mod = _sys.modules.get(mod_name)
        if mod is None or not hasattr(mod, "_PROD_ENV"):
            continue
        patchers.append(_mock.patch.object(mod, "_PROD_ENV", missing))
    for p in patchers:
        p.start()
    try:
        yield
    finally:
        for p in patchers:
            p.stop()


# ---------------------------------------------------------------------------
# 9. 禁止测试真起 ollama（2026-12-01 12:01 弹窗事故根治）
#    事故实锤：全仓回归跑到中途，桌面上冒出一串 `ollama.exe serve`——父进程
#    就是 pytest 本身（psutil 实抓 pid 3500）。链路：上面第 4 层 TEST_ISOLATION
#    把 CLOUD_URL 黑洞化成 127.0.0.1:1 → brain._cloud_reachable() 判「云端不可达」
#    → _probe_local_with_launch() 走真实拉起分支 → local_model_launcher
#    ._start_ollama() 真起 ollama。凡漏 mock 的用例都会静默在老板桌面上开模型。
#    本夹具把拉起器钉成「一碰就炸」：漏 mock 的用例当场红并点名，而不是静默
#    起进程。拉起器自身单测（test_local_model_launcher）用 mock Popen 验隐藏
#    参数，必须放行，否则把被测函数本身替换掉会误伤。
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _forbid_real_ollama_launch(request, monkeypatch):
    fspath = str(getattr(request.node, "fspath", ""))
    if "test_local_model_launcher" in fspath:
        yield
        return
    try:
        import local_model_launcher as _lml
    except Exception:
        yield
        return

    def _blocked(*_a, **_k):
        raise AssertionError(
            "测试禁止真起 ollama serve（local_model_launcher._start_ollama 未被 mock）"
            "——这会在桌面上真开模型。请在用例里 mock 拉起器。")

    monkeypatch.setattr(_lml, "_start_ollama", _blocked)
    yield

# ---------------------------------------------------------------------------
# 10. 意识包签名私钥测试隔离（2026-12-08 哈希链批次配套）
#     soul_pack._load_or_create_signing_key 缺省落 agent_state（生产数据目录）
#     ——测试一跑导出就会在生产目录生成 soul_pack_signing.key。本夹具把签名
#     私钥路径钉到各用例自己的 tmp_path，生产目录零碰。
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _soul_pack_signing_key_isolation(tmp_path, monkeypatch):
    try:
        import soul_pack as _sp
    except Exception:
        yield
        return
    monkeypatch.setattr(_sp, "_signing_key_path",
                        lambda p=None: str(tmp_path / "soul_pack_signing.key"))
    yield
