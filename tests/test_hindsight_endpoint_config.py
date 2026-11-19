"""记忆库接管前置：Hindsight 服务地址必须可配置（批172 秘书，2026-11-19）。

背景：电脑端原来把 `http://127.0.0.1:9077/v1/...` 写死在 brain.py 里，
将来要把记忆库指向板端（数字灵魂/多端灾备）就得重新打包 exe。
现在地址改由 `XIAOJU3_HINDSIGHT_BASE` 配置，缺省值不变（行为零变化），
换端只改 .env 一行。

锚：
① 缺省仍是 127.0.0.1:9077 —— 没配环境变量的机器行为不变；
② 配了就以配置为准，末尾多余斜杠自动吸收（不出现 //v1）；
③ 路径尾巴 /v1/default/banks/xiaoju3-project/memories/recall 不变
   （bank 名与 recall 端点属于既有契约，见 tests/test_s2_parallel_recall.py）。
"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRAIN = os.path.join(ROOT, "brain.py")
TAIL = "/v1/default/banks/xiaoju3-project/memories/recall"

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _load_brain(base=None, modname="brain_hs_cfg_probe"):
    """按给定 env 载入 brain 模块（不污染已导入的 brain）。"""
    old = os.environ.get("XIAOJU3_HINDSIGHT_BASE")
    if base is None:
        os.environ.pop("XIAOJU3_HINDSIGHT_BASE", None)
    else:
        os.environ["XIAOJU3_HINDSIGHT_BASE"] = base
    try:
        spec = importlib.util.spec_from_file_location(modname, BRAIN)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        if old is None:
            os.environ.pop("XIAOJU3_HINDSIGHT_BASE", None)
        else:
            os.environ["XIAOJU3_HINDSIGHT_BASE"] = old
        sys.modules.pop(modname, None)


class HindsightEndpointConfigTests(unittest.TestCase):
    def test_default_stays_local_9077(self):
        """没配环境变量 → 仍是本机 9077，老机器行为不变。"""
        mod = _load_brain(None, "brain_hs_cfg_default")
        self.assertEqual(mod._HINDSIGHT_BASE, "http://127.0.0.1:9077")
        self.assertEqual(mod._HINDSIGHT_URL,
                         "http://127.0.0.1:9077" + TAIL)

    def test_env_overrides_base(self):
        """配了 XIAOJU3_HINDSIGHT_BASE → 以配置为准（指向板端示例）。"""
        mod = _load_brain("http://198.18.31.0:9080", "brain_hs_cfg_board")
        self.assertEqual(mod._HINDSIGHT_URL,
                         "http://198.18.31.0:9080" + TAIL)

    def test_trailing_slash_absorbed(self):
        """末尾斜杠被吸收，不会拼出 //v1 这种双斜杠。"""
        mod = _load_brain("https://board.local:9443/", "brain_hs_cfg_slash")
        self.assertEqual(mod._HINDSIGHT_URL,
                         "https://board.local:9443" + TAIL)
        self.assertNotIn("//v1", mod._HINDSIGHT_URL)

    def test_blank_env_falls_back_to_default(self):
        """空串/纯空白配置按没配处理，回落本机 9077（防手滑写成空值）。"""
        mod = _load_brain("   ", "brain_hs_cfg_blank")
        self.assertEqual(mod._HINDSIGHT_BASE, "http://127.0.0.1:9077")


if __name__ == "__main__":
    unittest.main()
