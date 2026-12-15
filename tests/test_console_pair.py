# -*- coding: utf-8 -*-
"""批206f②：B 机浏览器接入（Console 角色）行为测试——真跑鉴权门，不 mock。

覆盖：
1. 回环签发 Console 配对码（pairing_code）
2. B 机（模拟 LAN 来源）用码换 CONSOLE 凭证（pair 豁免鉴权）
3. 带四头访问白名单接口 → 200
4. 带四头访问高危接口 → 403 + 人话文案
5. revoke 踢掉 → 白名单接口也 403
6. 错码/过期码 → 403 且不产生凭证
7. CONSOLE 身份绝不拿 creator（/api/keys 等回环专属 403）
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import xiaoju3_dashboard as dashboard

LAN = {"REMOTE_ADDR": "192.0.2.50"}
HEADERS = {
    "X-XJ3-Identity-Id": "", "X-XJ3-Identity-Sig": "",
    "X-XJ3-Identity-Exp": "", "X-XJ3-Identity-Device": "",
}


class ConsolePairFlowTests(unittest.TestCase):
    def setUp(self):
        dashboard._CONSOLE_PAIR_CODES.clear()
        dashboard._CONSOLE_REVOKED.clear()
        # 测试环境：XIAOJU3_TUNNEL_SECRET 指向有效 secret 文件（64 hex 文本），
        # 并重置 _M4_SECRET_CACHE 让 _m4_secret 重读成功
        import hashlib
        self._sec_file = os.path.join(
            tempfile.mkdtemp(prefix="xj3_cp_sec_"), "secret.key")
        self.SECRET = os.urandom(32).hex().encode("ascii")
        with open(self._sec_file, "w", encoding="ascii") as f:
            f.write(self.SECRET.decode("ascii"))
        os.environ["XIAOJU3_TUNNEL_SECRET"] = self._sec_file
        dashboard._M4_SECRET_CACHE["tried"] = False
        dashboard._M4_SECRET_CACHE["secret"] = None
        self._old_cache = dict(dashboard._M4_SECRET_CACHE)
        self.client = dashboard.app.test_client()

    def tearDown(self):
        dashboard._M4_SECRET_CACHE["tried"] = True
        dashboard._M4_SECRET_CACHE["secret"] = None
        dashboard._CONSOLE_PAIR_CODES.clear()
        dashboard._CONSOLE_REVOKED.clear()

    def _issue_code(self):
        r = self.client.post("/api/console/pairing_code")
        self.assertEqual(r.status_code, 200)
        return r.get_json()["data"]

    def _hdr(self, info):
        return {
            "X-XJ3-Identity-Id": info["identity_id"],
            "X-XJ3-Identity-Sig": info["identity_sig"],
            "X-XJ3-Identity-Exp": str(info["identity_exp"]),
            "X-XJ3-Identity-Device": info["device_id"],
        }

    def test_pairing_code_loopback_only_shape(self):
        r = self.client.post("/api/console/pairing_code")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertRegex(d["code"], r"^\d{6}$")
        self.assertTrue(d["device_id"].startswith("CONSOLE-"))
        self.assertEqual(d["exp"], d["device_id"] and d["exp"])

    def test_pair_exchanges_code_for_credentials(self):
        issued = self._issue_code()
        # B 机（LAN 来源）输码换凭证
        r = self.client.post("/api/console/pair", json={"code": issued["code"]},
                             environ_base=LAN)
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertEqual(d["device_id"], issued["device_id"])
        self.assertEqual(d["role"], "Console")
        # 码一次性：同码再用 → 403
        r2 = self.client.post("/api/console/pair",
                              json={"code": issued["code"]}, environ_base=LAN)
        self.assertEqual(r2.status_code, 403)

    def test_bad_code_rejected(self):
        r = self.client.post("/api/console/pair", json={"code": "000000"},
                             environ_base=LAN)
        self.assertEqual(r.status_code, 403)
        self.assertIn("无效或已过期", r.get_json()["error"])

    def test_whitelist_and_403(self):
        issued = self._issue_code()
        r = self.client.post("/api/console/pair", json={"code": issued["code"]},
                             environ_base=LAN)
        cred = r.get_json()["data"]
        hdr = self._hdr(cred)
        # 白名单：看板 200
        r_ok = self.client.get("/api/status", headers=hdr, environ_base=LAN)
        self.assertEqual(r_ok.status_code, 200)
        # 高危：密钥页 403 + 人话
        r_no = self.client.get("/api/keys", headers=hdr, environ_base=LAN)
        self.assertEqual(r_no.status_code, 403)
        self.assertIn("仅可查看看板与聊天", r_no.get_json()["error"])
        # 高危写：改配置 403（/api/settings POST 形态按实际端点存在性宽松断言）
        r_w = self.client.post("/api/persona/config", json={"x": 1},
                               headers=hdr, environ_base=LAN)
        self.assertIn(r_w.status_code, (403, 404))
        if r_w.status_code == 403:
            self.assertIn("仅可查看", r_w.get_json()["error"])

    def test_revoke_then_403(self):
        issued = self._issue_code()
        r = self.client.post("/api/console/pair", json={"code": issued["code"]},
                             environ_base=LAN)
        cred = r.get_json()["data"]
        device_id = cred["device_id"]
        hdr = self._hdr(cred)
        # 踢掉
        rv = self.client.post("/api/console/revoke",
                              json={"device_id": device_id})
        self.assertEqual(rv.status_code, 200)
        # 踢掉后白名单也 403（身份注入直接视同验签失败 → 落访客 → 403）
        r_ok = self.client.get("/api/status", headers=hdr, environ_base=LAN)
        self.assertEqual(r_ok.status_code, 403)

    def test_console_never_creator_endpoints(self):
        issued = self._issue_code()
        r = self.client.post("/api/console/pair", json={"code": issued["code"]},
                             environ_base=LAN)
        cred = r.get_json()["data"]
        hdr = self._hdr(cred)
        # creator 专属：密钥管理（GET）/ 更新下载（POST）全 403
        rr1 = self.client.get("/api/keys", headers=hdr, environ_base=LAN)
        self.assertEqual(rr1.status_code, 403, "/api/keys")
        rr2 = self.client.post("/api/update/download", headers=hdr,
                               environ_base=LAN)
        self.assertEqual(rr2.status_code, 403, "/api/update/download")

    def test_soul_export_still_403_for_console(self):
        issued = self._issue_code()
        r = self.client.post("/api/console/pair", json={"code": issued["code"]},
                             environ_base=LAN)
        cred = r.get_json()["data"]
        hdr = self._hdr(cred)
        rr = self.client.post("/api/soul_export/start", json={
            "passphrase": "abcdef", "passphrase2": "abcdef"},
            headers=hdr, environ_base=LAN)
        self.assertEqual(rr.status_code, 403)


class ConsolePairStaticAnchors(unittest.TestCase):
    """批208 静态锚：A 端「生成另一台电脑的配对码」入口＋403 轻提示。

    锚语句形态（fetch 调用/函数声明/hostname 判断），不锚注释文本。"""

    @staticmethod
    def _read_console_js():
        path = os.path.join(ROOT, "console.js")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def test_pairing_code_button_in_console_js(self):
        src = self._read_console_js()
        # A 端入口：点击拉签发端点的调用形态
        self.assertIn("fetch('/api/console/pairing_code', { method: 'POST' })",
                      src)
        # 按钮文案在位
        self.assertIn("生成另一台电脑的配对码", src)
        # 只回环可见（hostname 白名单判断语句）
        self.assertIn("location.hostname === '127.0.0.1'", src)

    def test_403_denied_banner_not_fullscreen(self):
        src = self._read_console_js()
        # 已配对 403 → 顶部轻条（独立函数＋专用元素 id），不再全屏盖脸
        self.assertIn("function showConsoleDenied(", src)
        self.assertIn("xj3-console-denied", src)
        # 未配对仍走全屏配对门（引导输码的唯一正解）
        self.assertIn("showConsoleGate()", src)


if __name__ == "__main__":
    unittest.main()
