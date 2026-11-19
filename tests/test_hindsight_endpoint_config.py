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


def _load_brain(base=None, modname="brain_hs_cfg_probe", **envs):
    """按给定 env 载入 brain 模块（不污染已导入的 brain）。"""
    keys = ("XIAOJU3_HINDSIGHT_BASE", "XIAOJU3_HINDSIGHT_BANK",
            "XIAOJU3_HINDSIGHT_TOTAL_BANK")
    old = {k: os.environ.get(k) for k in keys}
    os.environ.pop("XIAOJU3_HINDSIGHT_BASE", None)
    os.environ.pop("XIAOJU3_HINDSIGHT_BANK", None)
    os.environ.pop("XIAOJU3_HINDSIGHT_TOTAL_BANK", None)
    if base is not None:
        os.environ["XIAOJU3_HINDSIGHT_BASE"] = base
    for k, v in envs.items():
        os.environ[k] = v
    try:
        spec = importlib.util.spec_from_file_location(modname, BRAIN)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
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


class HindsightBankConfigTests(unittest.TestCase):
    """一总多分（2026-11-19）：分记忆 bank 可配，总记忆 bank 缺省跟随分记忆。"""

    def test_default_bank_unchanged(self):
        mod = _load_brain(None, "brain_hs_bank_default")
        self.assertEqual(mod._HINDSIGHT_BANK, "xiaoju3-project")
        self.assertEqual(mod._HINDSIGHT_TOTAL_BANK, "xiaoju3-project")
        self.assertIn("/banks/xiaoju3-project/memories/recall",
                      mod._HINDSIGHT_URL)

    def test_branch_bank_env(self):
        """各端分记忆各自一个 bank（PC/手机/板端互不污染）。"""
        mod = _load_brain(None, "brain_hs_bank_pc",
                          XIAOJU3_HINDSIGHT_BANK="xiaoju3-pc")
        self.assertEqual(mod._HINDSIGHT_BANK, "xiaoju3-pc")
        self.assertIn("/banks/xiaoju3-pc/memories/recall", mod._HINDSIGHT_URL)
        # 没配总库 → 总库跟随分库（= 旧行为，不影响现有部署）
        self.assertEqual(mod._HINDSIGHT_TOTAL_BANK, "xiaoju3-pc")

    def test_total_bank_independent(self):
        """配了总库 → 总库独立于分库（回传器写它，日常读分库）。"""
        mod = _load_brain(None, "brain_hs_bank_total",
                          XIAOJU3_HINDSIGHT_BANK="xiaoju3-phone",
                          XIAOJU3_HINDSIGHT_TOTAL_BANK="xiaoju3-total")
        self.assertEqual(mod._HINDSIGHT_BANK, "xiaoju3-phone")
        self.assertEqual(mod._HINDSIGHT_TOTAL_BANK, "xiaoju3-total")
        self.assertIn("/banks/xiaoju3-phone/memories/recall", mod._HINDSIGHT_URL)
        self.assertNotIn("xiaoju3-total", mod._HINDSIGHT_URL)


if __name__ == "__main__":
    unittest.main()
