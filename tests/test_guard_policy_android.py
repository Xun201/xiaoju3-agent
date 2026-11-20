# -*- coding: utf-8 -*-
"""代操作禁区锚（老板 2026-11-20 红线：银行/支付/金融类直接断掉）。

两道锚：
  ① GuardPolicy 必须真的按包名关键词判定，且自家 App 有明确豁免；
  ② 接管悬浮窗在「目标包名命中禁区」时必须强制转红（blocked），
     不允许调用方用 tone=active 绕过；且全类不许出现「确认后继续」后门。
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA = os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                    "java", "com", "xun", "xiaoju3")


def _read(name):
    with open(os.path.join(JAVA, name), encoding="utf-8") as f:
        return f.read()


class GuardPolicyAnchors(unittest.TestCase):

    def test_finance_keywords_cover_bank_pay_finance(self):
        src = _read("GuardPolicy.java")
        for kw in ("bank", "alipay", "unionpay", "securities", "fund",
                   "binance", "wallet"):
            self.assertIn('"%s' % kw, src, "缺关键词：%s" % kw)
        self.assertIn("isFinancial", src)
        # 自家 App 必须豁免，否则自己接自己都会被禁
        self.assertIn("com.xun.xiaoju3", src)

    def test_no_continue_backdoor(self):
        for name in ("GuardPolicy.java", "TakeoverOverlayPlugin.java"):
            src = _read(name).lower()
            for bad in ("continueafter", "bypass", "allowoverride",
                        "confirmcontinue", "whitelistexception"):
                self.assertNotIn(bad, src, "%s 出现后门串：%s" % (name, bad))

    def test_overlay_forces_blocked_for_finance(self):
        src = _read("TakeoverOverlayPlugin.java")
        i = src.index("public void show(")
        body = src[i:i + 700]
        self.assertIn("GuardPolicy.isFinancial(pkg)", body,
                      "show() 必须自己复查禁区，不能只信调用方传的 tone")
        self.assertIn('tone = "blocked"', body)

    def test_check_package_plugin_method_exists(self):
        src = _read("TakeoverOverlayPlugin.java")
        self.assertIn("public void checkPackage(", src)
        self.assertIn('ret.put("blocked", blocked)', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
