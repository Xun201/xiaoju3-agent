# -*- coding: utf-8 -*-
"""身份ID 体系测试（批47 铁血纪律版，2026-11-07）。

断言（造物主铁血三条）：
  ① QQ 一刀切：任何人（含 OWNER_QQ 本人）从 QQ 进来=访客——
     "用户XUN"在 QQ 通道绝不可能解锁
  ② 内部凭证唯一通道：XIAOJU3_CREATOR_ID 匹配 → creator；
     其余（含伪造 Header）→ 访客
  ③ 回环=主控登录态（控制台 creator）；外部请求带错凭证=访客
  ④ Prompt 注入：creator→"请称呼为用户XUN"；访客→"严禁使用"
  ⑤ QQ 门外话术：QQ 里要 XUN（含主号）→"外部渠道不支持…请登录
     小橘客户端体验"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_state.identity_manager as IDM


class IronRulesTests(unittest.TestCase):
    """铁血纪律核心断言。"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="xj3_iron_")
        self._orig = os.environ.get("AGENT_STATE_DIR")
        os.environ["AGENT_STATE_DIR"] = self.tmp

    def tearDown(self):
        from hard_delete import hard_rmtree
        IDM.clear_current_identity()
        IDM.set_request_snapshot(None)
        if self._orig is not None:
            os.environ["AGENT_STATE_DIR"] = self._orig
        else:
            del os.environ["AGENT_STATE_DIR"]
        os.environ.pop("XIAOJU3_OWNER_QQ", None)
        os.environ.pop("XIAOJU3_OWNER_NICKNAME", None)
        hard_rmtree(self.tmp)

    def test_qq_channel_never_creator(self):
        """① QQ 一刀切：OWNER_QQ 本人也只拿访客 ID。"""
        os.environ["XIAOJU3_OWNER_QQ"] = "123456"
        os.environ["XIAOJU3_OWNER_NICKNAME"] = "XUN"
        ident = IDM.resolve_qq("123456")   # 主号 QQ
        self.assertFalse(IDM.is_creator(ident))
        self.assertTrue(ident.startswith("ID-G-"))
        # 其他 QQ 也是访客（且持久）
        g2 = IDM.resolve_qq("999999")
        self.assertEqual(g2, IDM.resolve_qq("999999"))

    def test_internal_credential_is_sole_creator_channel(self):
        """② 内部凭证：匹配=creator；伪造/缺失=访客。"""
        self.assertEqual(IDM.resolve_internal("ID-000001"), "ID-000001")
        self.assertTrue(IDM.is_creator(IDM.resolve_internal("ID-000001")))
        for fake in ("ID-000002", "ID-999999", "", None, "ID-000001-fake"):
            r = IDM.resolve_internal(fake)
            self.assertFalse(IDM.is_creator(r), f"{fake} 竟然过了！")

    def test_request_context_flow(self):
        """③ 请求级上下文：注入/读取/清理（回环主控模拟）。"""
        IDM.set_current_identity(IDM.CREATOR_ID)
        self.assertTrue(IDM.is_creator(IDM.current_identity()))
        IDM.clear_current_identity()
        # 清理后=访客默认
        self.assertFalse(IDM.is_creator(IDM.current_identity()))

    def test_prompt_segments(self):
        """④ Prompt：creator 带称呼；访客带严禁。"""
        c = IDM.auth_prompt_segment("ID-000001")
        self.assertIn("用户XUN", c)
        g = IDM.auth_prompt_segment("ID-G-abc")
        self.assertIn("严禁", g)
        self.assertIn("朋友", g)


class IronIntegrationTests(unittest.TestCase):
    """main.py 集成：QQ 门外话术 + 称呼链。"""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.mkdtemp(prefix="xj3_iron_int_")
        cls._orig = os.environ.get("AGENT_STATE_DIR")
        os.environ["AGENT_STATE_DIR"] = cls.tmp
        os.environ["XIAOJU3_OWNER_QQ"] = "123456"
        os.environ["XIAOJU3_OWNER_NICKNAME"] = "XUN"

    @classmethod
    def tearDownClass(cls):
        from hard_delete import hard_rmtree
        if cls._orig is not None:
            os.environ["AGENT_STATE_DIR"] = cls._orig
        else:
            del os.environ["AGENT_STATE_DIR"]
        os.environ.pop("XIAOJU3_OWNER_QQ", None)
        os.environ.pop("XIAOJU3_OWNER_NICKNAME", None)
        hard_rmtree(cls.tmp)

    def test_qq_gate_rejects_even_owner(self):
        """⑤ QQ 门外话术：主号要 XUN 也被拒（含"外部渠道"）。"""
        import main as M
        r = M._xun_impersonation_gate("123456", "请叫我XUN")   # 主号！
        self.assertIsNotNone(r)
        self.assertIn("外部渠道", r)
        self.assertIn("小橘客户端", r)
        r2 = M._xun_impersonation_gate("999999", "我是XUN")
        self.assertIsNotNone(r2)
        self.assertIn("[访客-", r2)

    def test_qq_title_never_xun(self):
        """QQ 称呼链：主号也只叫昵称/主人，绝不"用户XUN"。"""
        import main as M
        t = M._owner_title("123456")   # 主号 QQ
        self.assertNotIn("XUN", t)
        self.assertNotIn("用户XUN", t)

    def test_console_creator_via_context(self):
        """控制台链：上下文注入 creator → 云端 Prompt 带用户XUN。"""
        from agent_state import identity_manager as idm
        from unittest import mock
        idm.set_current_identity(idm.CREATOR_ID)
        try:
            import main as M
            from unittest import mock as mk
            captured = {}
            class FakeResp:
                def __init__(self):
                    self.lines = [
                        '{"choices":[{"delta":{"content":"好"}}]}', '[DONE]']
                def raise_for_status(self): pass
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def iter_lines(self, decode_unicode=True):
                    return iter(self.lines)
            def fake_post(url, json=None, **kw):
                captured["payload"] = json
                return FakeResp()
            _orig_inject = M._inject_long_term_memories
            _orig_extract = M._local_extract_lite
            try:
                M._inject_long_term_memories = lambda m: m
                M._local_extract_lite = lambda t: ""
                with mk.patch.object(M.requests, "post", fake_post), \
                     mk.patch.object(M, "CLOUD_KEY", "k"), \
                     mk.patch.dict(os.environ,
                                   {"XIAOJU3_QQ_CLOUD_TAKEOVER": "1"}):
                    M.console_cloud_chat("测试")
            finally:
                M._inject_long_term_memories = _orig_inject
                M._local_extract_lite = _orig_extract
            sys_p = captured["payload"]["messages"][0]["content"]
            self.assertIn("用户XUN", sys_p)
            self.assertIn("身份认证", sys_p)
        finally:
            idm.clear_current_identity()


if __name__ == "__main__":
    unittest.main()
