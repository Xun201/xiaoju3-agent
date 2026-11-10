# -*- coding: utf-8 -*-
"""小橘3号 · 双根路径锚（exe 打包基建，方案见 docs/EXE_PACKAGING_PLAN.md §1）。

两根语义：
- RESOURCE_ROOT（资源根，只读）：程序自带静态资源的所在——assets/、前端三件套
  （index.html / console.js / desktop-pet.js）、plugins/、.env.example 等"随程序
  分发、运行期绝不写"的东西从这里读。非 frozen（python 直跑）即项目根；
  PyInstaller onefile 冻结后为 sys._MEIPASS（每次启动解压的临时目录，启动即焚）。
- DATA_ROOT（数据根，可写持久）：运行时数据的家——xiaoju3_data/（.env、启动日志）、
  agent_state/（身份/记忆/历史）、workspace/、backups/、dev_logs/ 等"首次运行自动
  生成、跨重启持久"的东西锚定这里。冻结后为 exe 所在目录。

判定基准：sys.frozen 由 PyInstaller bootloader 设置。非 frozen 下两根恒等——
这是"每步全绿、现网 python 直跑行为零变化"的根基（方案 §1.1）。

步 1a 口径：本模块为无人调用的新基建；步 1b 起各模块路径锚逐点切换到这里。
"""
import os
import sys

FROZEN = getattr(sys, "frozen", False)


def _resolve(frozen, meipass, executable):
    """纯函数：由 (frozen, _MEIPASS, sys.executable) 解析 (资源根, 数据根)。

    抽成纯函数供测试直接覆盖三种形态，无需真实冻结环境；
    非 frozen 分支以本模块自身位置（项目根）为锚。
    """
    if frozen:
        resource_root = meipass
        data_root = os.path.dirname(os.path.abspath(executable))
    else:
        resource_root = os.path.dirname(os.path.abspath(__file__))
        data_root = resource_root
    return resource_root, data_root


RESOURCE_ROOT, DATA_ROOT = _resolve(
    FROZEN, getattr(sys, "_MEIPASS", None), sys.executable
)


# ==================== #222 双版本数据隔离（2026-11-05 老板批复）====================
# 测试版身份判定：env XIAOJU3_TEST_BUILD=1（打包脚本 --test 变体注入）。
# 判定结果在 import 本模块时固化（TEST_BUILD 常量），后续各模块统一消费。
# import 副作用（apply_test_build）在 Python 直跑/冻结形态下都先于
# xiaoju3.py 读 AGENT_STATE_DIR 等键执行（dashboard import paths 在
# import xiaoju3 前），确保 env 覆盖生效。
TEST_BUILD = str(os.environ.get("XIAOJU3_TEST_BUILD", "0")).strip().lower() \
    in ("1", "true", "on")


def is_test_build():
    """#222 测试版判定（paths.py 单一事实源）。"""
    return TEST_BUILD


def test_data_dir(base=None):
    """测试版数据目录名：数据根下 xiaoju3_data_test（正式版 xiaoju3_data）。"""
    base = base or DATA_ROOT
    return os.path.join(base, "xiaoju3_data_test")


def apply_test_build():
    """#222 测试版 env 预注入（import 副作用，幂等）：
    - AGENT_STATE_DIR / XIAOJU3_BREAKER_DB_PATH 等数据路径键 → _test 目录；
    - .env.test 隔离：不存在则自动从正式 .env 复制一份（老板令：测试版
      只读 .env.test，折腾 Key 不伤正式配置）。
    仅 TEST_BUILD=True 时有动作；正式版零行为变化。
    """
    if not TEST_BUILD:
        return
    tdir = test_data_dir()
    os.makedirs(tdir, exist_ok=True)
    # 数据路径键重定向（setdefault 语义：用户显式设的不覆盖）
    overrides = {
        "AGENT_STATE_DIR": os.path.join(tdir, "agent_state"),
        "XIAOJU3_BREAKER_DB_PATH": os.path.join(tdir, "agent_state",
                                                "breaker_memory.db"),
        "WORKSPACE": os.path.join(tdir, "workspace"),
    }
    for k, v in overrides.items():
        os.environ.setdefault(k, v)
    # .env.test 隔离复制（首次）
    prod_env = os.path.join(DATA_ROOT, ".env")
    test_env = os.path.join(DATA_ROOT, ".env.test")
    if not os.path.isfile(test_env) and os.path.isfile(prod_env):
        try:
            import shutil
            shutil.copy2(prod_env, test_env)
            print(f"🧪 [#222] 已生成 .env.test（测试版专用，正式 .env 不受影响）")
        except OSError as e:
            print(f"⚠️ [#222] .env.test 复制失败（测试版将无配置）: {e}")


apply_test_build()   # import 副作用：读到 TEST_BUILD 即生效


# ---------------------------------------------------------------------------
# 8. 机箱原则守卫（M6，2026-11-10）：生产不得依赖开发仓库路径
#    事故来源：生产 .env 的 TUNNEL_SECRET/IDENTITY/CAFILE 全指向
#    F:\Orangepi_number3\...，仓库一移/一删生产隧道即死（真实实锤）。
#    本函数只做**只读检测**，返回仍指向开发仓库的配置键名；启动时打警告，
#    不改配置、不阻断启动（误报不能把生产搞挂）。
# ---------------------------------------------------------------------------
REPO_DEP_KEYS = (
    "XIAOJU3_TUNNEL_SECRET",
    "XIAOJU3_TUNNEL_IDENTITY",
    "XIAOJU3_TUNNEL_CAFILE",
    "XIAOJU3_COLLAB_SYNC",
    "XIAOJU3_COLLAB_TASK",
)


def repo_dependency_violations(env=None, data_root=None):
    """返回仍指向开发仓库（目录名含 Orangepi_number3）的配置键列表。

    纯函数：env/data_root 可注入，离线可测。判据=值像绝对路径且包含
    `Orangepi_number3`；已在 DATA_ROOT 之下的不报（那才是安装目录自己）。
    """
    env = os.environ if env is None else env
    root = os.path.abspath(data_root or DATA_ROOT)
    out = []
    for key in REPO_DEP_KEYS:
        val = str(env.get(key) or "").strip()
        if not val:
            continue
        if "Orangepi_number3" not in val:
            continue
        try:
            under_install = os.path.commonpath(
                [os.path.abspath(val if not val.lower().endswith((".md", ".json", ".pem", ".key")) else os.path.dirname(val)), root]) == root
        except (ValueError, OSError):
            under_install = False
        if not under_install:
            out.append(key)
    return out
