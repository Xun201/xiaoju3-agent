# -*- coding: utf-8 -*-
"""M2.10.8 红墙拆除回归锚（2026-11-02 正式版报错墙事故）。

队长真机实锤：v1.2.1 正式版屏幕上下两道血红 JS 报错横幅（mJsErrTrap+
mFatalBar 双拦截器）+818 行 null.appendChild 崩溃（.pair-card 类名从未赋值
查询恒 null）。本锚锁死四条铁律：
  ①错误只进 console/localStorage，DOM 渲染红墙=永久禁止
  ②vConsole 强制激活（白屏诊断版）不得留在正式版——只留 7 连点暗门
  ③loadHistory 必须 Array.isArray 强校验（not iterable 根治）
  ④配对门挂载点判空兜底+pair-card 类名在位
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class RedWallDemolitionAnchors(unittest.TestCase):
    """红墙拆除：错误上屏的 DOM 创建代码必须物理不存在。"""

    def test_no_error_wall_dom_creation(self):
        """锚①：html 里不允许再出现错误横幅的 DOM 创建（createElement 红墙）。"""
        html = _read("mobile.html")
        self.assertNotIn("id = 'mJsErrTrap'", html,
                         "mJsErrTrap 红墙复活——错误只许进 console")
        self.assertNotIn("id = 'mFatalBar'", html,
                         "mFatalBar 红墙复活——错误只许进 console/localStorage")
        # 拦截器本体必须在（console 通道保留，vConsole 可查）
        self.assertIn("window.onerror", html, "错误拦截器被整体删除=静默回退")

    def test_no_forced_vconsole(self):
        """锚②：强制诊断版（无条件加载 vConsole 悬浮球）不得回流。"""
        js = _read("mobile_app.js")
        self.assertNotIn("强制激活", js, "vConsole 强制激活回流——只留 7 连点暗门")
        self.assertNotIn("forceLoadVConsole", js, "强制加载函数回流")
        # 暗门保留（产品形态的诊断入口）
        self.assertIn("xj3_dev_mode", js, "7 连点暗门（localStorage 持久化）必须保留")


class HistoryRobustnessAnchors(unittest.TestCase):
    """loadHistory 强类型校验+欢迎气泡兜底。"""

    def test_array_isinstance_guard(self):
        """锚③：messages 必须 Array.isArray 才进循环。"""
        js = _read("mobile_app.js")
        self.assertIn("Array.isArray(res.data.messages)", js,
                      "强类型校验缺失——not iterable 崩溃风险回归")

    def test_welcome_bubble(self):
        """锚④a：空历史/异常历史=欢迎气泡，绝不白屏。"""
        js = _read("mobile_app.js")
        self.assertIn("function renderWelcomeIfEmpty", js, "欢迎气泡兜底缺失")
        self.assertIn("w.id = 'mWelcome'", js, "欢迎气泡必须有稳定 id 供真历史替换")

    def test_pair_card_class_and_guard(self):
        """锚④b：pair-card 类名在位+挂载判空兜底。"""
        js = _read("mobile_app.js")
        self.assertIn("card.className = 'pair-card'", js,
                      "门卡片类名缺失——querySelector('.pair-card') 恒 null=818 崩溃根")
        self.assertIn("(pc || gate).appendChild(err)", js,
                      "红字提示挂载无判空兜底")


class ThreeSourceSyncAnchors(unittest.TestCase):
    """三源一致：root 与 android 两份拷贝必须同源（红墙修复三处同步）。"""

    def test_mobile_app_js_three_source_sync(self):
        import hashlib
        h = []
        for p in ("mobile_app.js",
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile_app.js"),
                  os.path.join("android_app", "www", "mobile_app.js")):
            with open(os.path.join(PROJECT_ROOT, p), "rb") as f:
                h.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(h)), 1, "mobile_app.js 三源 SHA 不一致: %r" % h)

    def test_entry_html_three_source_sync(self):
        import hashlib
        h = []
        for p in ("mobile.html",
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "index.html"),
                  os.path.join("android_app", "www", "index.html")):
            with open(os.path.join(PROJECT_ROOT, p), "rb") as f:
                h.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(h)), 1, "入口 html 三源 SHA 不一致: %r" % h)


if __name__ == "__main__":
    unittest.main()
