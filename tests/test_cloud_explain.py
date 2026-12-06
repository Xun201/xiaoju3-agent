# -*- coding: utf-8 -*-
"""批205：「为什么手机版只用云端」说明卡锚（每次打开都弹＋两动作＋设置入口）。

老板口径（2026-12-06）：每次打开 App 都弹（启动后界面出来即弹，不等连接）；
卡片两动作——「知道了」只关这次下次还弹、「不再提醒」永久不自动弹（设置
可重看）；文案固定三段。桩测四条：①首次启动会弹 ②不点任何钮、新页面仍弹
③点了「不再提醒」后启动不弹 ④设置入口能重看。"""
import importlib.util
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


class CloudExplainStaticAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("mobile_app.js")

    def test_both_actions_present(self):
        self.assertIn("'知道了'", self.js)
        self.assertIn("'不再提醒'", self.js)
        self.assertIn("xj3_cloud_explain_muted", self.js)
        self.assertIn("localStorage.setItem(CLOUD_EXPLAIN_MUTED, '1')", self.js)

    def test_every_launch_trigger_in_init(self):
        # 每次启动都弹：init 尾部 setTimeout(maybeShowCloudExplain, 800)
        self.assertIn("setTimeout(maybeShowCloudExplain, 800);", self.js)

    def test_no_connection_hooked_trigger(self):
        # 触发不挂连接成功处（wave_ack toast 行后 3 行内不得出现调用）
        i = self.js.index("toast('中继隧道已建立（端到端加密）')")
        window = self.js[i:i + 260]
        self.assertNotIn("maybeShowCloudExplain", window)

    def test_settings_entry(self):
        self.assertIn("为什么手机版只用云端", self.js)
        self.assertIn("showCloudExplainCard();", self.js)

    def test_copy_three_paragraphs(self):
        for seg in ("手机能塞下的模型太小（1.5B～3B）",
                    "联网时它跟电脑上一样靠谱",
                    "不会硬编话来糊弄你"):
            self.assertIn(seg, self.js)

    def test_non_blocking_sheet(self):
        # 非模态：无全屏遮罩层（fixed inset:0 的 backdrop 不许出现）
        i = self.js.index("function showCloudExplainCard")
        body = self.js[i:self.js.index("function maybeShowCloudExplain")]
        self.assertNotIn("inset:0", body.replace("left:0;right:0;", ""))


class CloudExplainRuntimeStub(unittest.TestCase):
    """node 桩真跑：①无标记→弹 ②「不再提醒」标记→不弹 ③设置入口直驱可重看。"""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("环境无 node，跳过")

    def _run(self, seed_extra=""):
        here = os.path.join(ROOT, "tests")
        spec = importlib.util.spec_from_file_location(
            "relay_harness_ce", os.path.join(here, "test_mobile_relay.py"))
        tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tr)
        prefix = (tr.SODIUM_STUB + "\n"
                  + "global.__SEED = {'xj3_relay_on': '0'" + seed_extra + "};\n"
                  + "global.__WS_MODE = 'ok';\n")
        footer = tr.FOOTER_TMPL % {"scenario": "cloudexplain", "wait": 1300}
        footer += ("\nsetTimeout(function () {"
                   "console.log('__CE__' + JSON.stringify({"
                   "card: !!document.getElementById('mCloudExplain'),"
                   " muted: global.localStorage.getItem('xj3_cloud_explain_muted')"
                   "}));}, 1100);\n")
        return tr._run_node(prefix, extra_footer=footer, wait=1500)

    def _ce(self, proc):
        out = proc.stdout.decode("utf-8", "replace")
        assert "__CE__" in out, "缺 __CE__ 标记: " + out[-300:]
        return json.loads(out[out.index("__CE__") + len("__CE__"):].splitlines()[0])

    def test_first_launch_shows_card(self):
        proc = self._run()
        got = self._ce(proc)
        self.assertTrue(got["card"], "首次启动必须弹说明卡")
        self.assertIsNone(got["muted"])

    def test_muted_never_shows(self):
        proc = self._run(seed_extra=", 'xj3_cloud_explain_muted': '1'")
        got = self._ce(proc)
        self.assertFalse(got["card"], "「不再提醒」后启动不得再弹")
        self.assertEqual(got["muted"], "1")

    def test_settings_direct_drive_shows_even_muted(self):
        # 设置入口直驱：muted 之下仍能重看（showCloudExplainCard 不看标记）
        here = os.path.join(ROOT, "tests")
        spec = importlib.util.spec_from_file_location(
            "relay_harness_ce2", os.path.join(here, "test_mobile_relay.py"))
        tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tr)
        prefix = (tr.SODIUM_STUB + "\n"
                  + "global.__SEED = {'xj3_relay_on': '0',"
                    " 'xj3_cloud_explain_muted': '1'};\n"
                  + "global.__WS_MODE = 'ok';\n")
        driver = ("setTimeout(function () {"
                  "window.__xj3Mobile.showCloudExplainCard();}, 100);\n")
        footer = tr.FOOTER_TMPL % {"scenario": "ce2", "wait": 900}
        footer += ("\nsetTimeout(function () {"
                   "console.log('__CE2__' + JSON.stringify({"
                   "card: !!document.getElementById('mCloudExplain')}));}, 800);\n")
        proc = tr._run_node(prefix, extra_footer=driver + footer, wait=1200)
        out = proc.stdout.decode("utf-8", "replace")
        assert "__CE2__" in out, out[-300:]
        got = json.loads(out[out.index("__CE2__") + len("__CE2__"):].splitlines()[0])
        self.assertTrue(got["card"], "设置入口必须能重看（muted 不拦直驱）")


if __name__ == "__main__":
    unittest.main()
