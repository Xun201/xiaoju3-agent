# -*- coding: utf-8 -*-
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
    "XIAOJU3_TEST_NO_LAN_AUTH": "1",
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
