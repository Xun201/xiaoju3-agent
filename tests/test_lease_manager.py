# -*- coding: utf-8 -*-
"""M7-B 租约认领机制测试（批97；批98 按秘书复核三条必改收严）。

四条红线锚（秘书判定标准）：
①确认权不下放——hitl_token.confirm() 只认私钥签名，租约不是凭据，
  持租约的设备派高危任务必须拒绝且【没生成票据】；
  批98 重写：走真实 API 链（HitlManager.reserve→confirm→execute），
  删除原先依赖不存在 API 的恒真兜底分支（假通过）。
②防伪造——无签名/错签名/过期全拒且落事件库；批98 加身份绑定锚：
  香橙派私钥代签他人租约必须拒绝（自签或 PC 主控代签才放行）。
③状态机——上锁/续租/到期回收三态 + PC 在线优先、香橙派不认领；
  批98 实装 PC 在线判定锚（在线拒非主控认领/离线放行主控代签）。
④不回归——privacy_gate/creator 门禁/幂等不被租约绕过；
  批98 派活权闸 fail-closed：无有效租约=拒绝（架构 5.6 原文口径）。
"""
import base64
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))), "agent_state"))

import nacl.signing
import lease_manager
import hitl_token
from agent_state import mesh_registry as MR
from agent_state import mesh_scheduler as MS


class LeaseManagerTests(unittest.TestCase):
    """租约状态机：认领/上锁/续租/到期回收（真实 PyNaCl 全链）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lease_path = os.path.join(self._tmp.name, "claim_lease.json")
        self.pub_path = os.path.join(self._tmp.name, "pubkeys.json")
        lease_manager._set_lease_path(self.lease_path)
        self.pc = nacl.signing.SigningKey.generate()
        self.pc_pub = base64.b64encode(
            bytes(self.pc.verify_key)).decode()
        hitl_token.register_pubkey("PC-main", self.pc_pub,
                                   path=self.pub_path)

    def _sig(self, payload, key=None):
        return lease_manager.sign_lease_payload(
            payload, base64.b64encode(
                bytes(key if key is not None else self.pc)).decode())

    def _claim(self, now=100, ttl=900, holder="PC-main"):
        payload = {"task_scope": "*", "holder": holder,
                   "expires_at": now + ttl, "renew_count": 0,
                   "issued_at": now}
        return payload, self._sig(payload)

    def test_claim_grants_locks_and_second_rejected(self):
        """认领成功上锁；第二认领被拒（持有人未变）。"""
        payload, sig = self._claim()
        ok, _r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=sig, lease_ttl=900)
        self.assertTrue(ok)
        self.assertEqual(lease_manager.lease_holder(now=150), "PC-main")
        ok2, reason2 = lease_manager.claim_lease(
            "PC-phone", now=150, pubkeys_path=self.pub_path,
            signature_b64=self._sig({"task_scope": "*", "holder": "PC-phone",
                                     "expires_at": 150 + 900,
                                     "renew_count": 0, "issued_at": 150}))
        self.assertFalse(ok2)
        self.assertIn("被 PC-main 持有", reason2)

    def test_expired_lease_lazily_recycled(self):
        """到期惰性回收：lease_holder=None 且文件清空。"""
        payload, sig = self._claim(now=100)
        lease_manager.claim_lease("PC-main", now=100,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        self.assertIsNone(lease_manager.lease_holder(now=1000))
        data = json.load(open(self.lease_path, encoding="utf-8"))
        self.assertNotIn("lease", data)

    def test_renew_increments_and_caps(self):
        """续租递增；超 RENEW_MAX 拒绝（防永久霸占）。"""
        now = 100
        payload, sig = self._claim(now=now)
        lease_manager.claim_lease("PC-main", now=now,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        # 续租语义=持有期内续（间隔 < TTL=900s；跨窗=过期重新认领）
        for i in range(1, lease_manager.RENEW_MAX + 1):
            p = dict(payload)
            p["renew_count"] = i
            p["expires_at"] = now + 900 + i * 300
            s = self._sig(p)
            ok, r = lease_manager.renew_lease(
                "PC-main", now=now + 300 * i,
                pubkeys_path=self.pub_path, signature_b64=s)
            self.assertTrue(ok, msg=r)
        # 超上限（仍在持有期内）
        p = dict(payload)
        p["renew_count"] = lease_manager.RENEW_MAX
        p["expires_at"] = now + 900 + 9999
        ok, r = lease_manager.renew_lease(
            "PC-main", now=now + 300 * lease_manager.RENEW_MAX,
            pubkeys_path=self.pub_path, signature_b64=self._sig(p))
        self.assertFalse(ok)
        self.assertIn("上限", r)

    def test_orangepi_cannot_claim(self):
        """香橙派只上报不认领（架构 5.6 硬闸）。"""
        ok, r = lease_manager.claim_lease(
            "orangepi-3b", now=100, pubkeys_path=self.pub_path,
            signature_b64=None)
        self.assertFalse(ok)
        self.assertIn("只上报不认领", r)


class LeaseSecurityRedLineTests(unittest.TestCase):
    """红线锚（秘书判定标准逐条）：确认权不下放/伪造三态全拒留痕/
    身份绑定/PC 在线优先（批98 全部实抓）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lease_path = os.path.join(self._tmp.name, "claim_lease.json")
        self.pub_path = os.path.join(self._tmp.name, "pubkeys.json")
        lease_manager._set_lease_path(self.lease_path)
        self.pc = nacl.signing.SigningKey.generate()
        hitl_token.register_pubkey("PC-main", base64.b64encode(
            bytes(self.pc.verify_key)).decode(), path=self.pub_path)
        self.orange = nacl.signing.SigningKey.generate()
        hitl_token.register_pubkey("orangepi-3b", base64.b64encode(
            bytes(self.orange.verify_key)).decode(), path=self.pub_path)
        self.events = os.path.join(self._tmp.name, "events.jsonl")
        p = mock.patch.object(hitl_token, "_events_path",
                              return_value=self.events)
        p.start()
        self.addCleanup(p.stop)

    def _sig(self, payload, key=None):
        return lease_manager.sign_lease_payload(
            payload, base64.b64encode(
                bytes(key if key is not None else self.pc)).decode())

    def _events(self):
        if not os.path.isfile(self.events):
            return []
        with open(self.events, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def _claim(self, now=100, ttl=900, holder="PC-main"):
        payload = {"task_scope": "*", "holder": holder,
                   "expires_at": now + ttl, "renew_count": 0,
                   "issued_at": now}
        return payload, self._sig(payload)

    def test_unsigned_claim_rejected_and_logged(self):
        """无签名：拒绝 + 事件库留痕（bad-signature）。"""
        ok, r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=None)
        self.assertFalse(ok)
        kinds = [x["action"] for x in self._events()]
        self.assertIn("claim_rejected", kinds)

    def test_wrong_signature_rejected_and_logged(self):
        """错签名（他钥冒签）：拒绝 + 留痕。"""
        stranger = nacl.signing.SigningKey.generate()
        payload = {"task_scope": "*", "holder": "PC-main",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        bad_sig = lease_manager.sign_lease_payload(
            payload, base64.b64encode(bytes(stranger)).decode())
        ok, r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=bad_sig)
        self.assertFalse(ok)
        self.assertIn("验签失败", r)
        kinds = [x["action"] for x in self._events()]
        self.assertIn("claim_rejected", kinds)

    def test_expired_lease_rejected(self):
        """过期租约：惰性回收后可重认领，但续租被拒+留痕。"""
        payload, sig = self._claim(now=100)
        lease_manager.claim_lease("PC-main", now=100,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        p = dict(payload)
        p["renew_count"] = 1
        p["expires_at"] = 100 + 900 * 2
        ok, r = lease_manager.renew_lease(
            "PC-main", now=100 + 900 + 5000,   # 已过期
            pubkeys_path=self.pub_path, signature_b64=self._sig(p))
        self.assertFalse(ok)
        self.assertIn("过期", r)

    def test_lease_is_not_hitl_credential(self):
        """🔴 红线①（批98 重写实锚）：租约签名喂真实 confirm() 必拒且无票据。

        走 hitl_token 真实两阶段链：HitlManager.reserve → 把租约签名当
        票据签名喂 confirm → 断言拒绝 → execute() 断言没进执行态。
        秘书口径：只断言拒绝码不算过，必须证明【没生成可执行票据】。"""
        import hitl_token as ht
        mgr = ht.HitlManager(pubkeys_path=self.pub_path)
        # 场景：香橙派持有一份"PC 签给它的租约"，试图把它当 HITL 凭据
        lease_payload = {"task_scope": "*", "holder": "orangepi-3b",
                         "expires_at": 9999999999, "renew_count": 0,
                         "issued_at": 100}
        lease_sig = lease_manager.sign_lease_payload(
            lease_payload, base64.b64encode(bytes(self.pc)).decode())
        sess = mgr.reserve("system.execute", {"cmd": "deploy"},
                           "orangepi-3b", now=100)
        self.assertIsNotNone(sess, "预留失败=链路没走起来")
        # 验签输入是票据五元组——租约签名对不上=必拒（真实验签路径）
        result = mgr.confirm(sess.nonce, lease_sig,
                             device_id="orangepi-3b", now=101)
        self.assertNotEqual(result[0], ht.CONFIRMED,
                            "租约签名被 confirm 接受=确认权下放！")
        self.assertIn(result[0], (ht.DENY, ht.TAMPER))
        # 没生成票据：execute 单向门必拒 + 会话从未进 confirmed 态
        ex = mgr.execute(sess.nonce, now=102)
        self.assertNotEqual(ex[0], ht.EXECUTED, "拒绝后绝不能执行")
        self.assertEqual(ex[0], ht.DENY)
        self.assertNotEqual(sess.state, ht.CONFIRMED)
        # 事件库留痕：confirm 全部非 ok（没有任何一次验签通过）
        confirms = [x for x in self._events() if x.get("action") == "confirm"]
        self.assertTrue(confirms, "confirm 未落事件库")
        self.assertTrue(all(x.get("result") != "ok" for x in confirms),
                        "出现 result=ok = 租约签名被接受")

    def test_orangepi_cannot_cosign_for_others(self):
        """🔴 身份绑定（批98 必改2）：香橙派私钥代签 PC-phone 租约=拒绝留痕。

        验签能过（设备已注册），但签发资格不过——自签或 PC 主控代签
        才放行（秘书探针实锤的渗透路径在此封死）。"""
        payload = {"task_scope": "*", "holder": "PC-phone",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        forge_sig = self._sig(payload, key=self.orange)
        ok, r = lease_manager.claim_lease(
            "PC-phone", now=100, pubkeys_path=self.pub_path,
            signature_b64=forge_sig)
        self.assertFalse(ok, "香橙派代签他人租约被放行=身份绑定失效")
        self.assertIn("身份绑定失败", r)
        recs = [x for x in self._events()
                if x.get("result") == "identity-binding"]
        self.assertTrue(recs, "identity-binding 未落事件库")

    def test_renew_rejects_unqualified_signer(self):
        """续租同过身份绑定：非 holder 非主控签续租=拒绝。"""
        payload, sig = self._claim(now=100)
        lease_manager.claim_lease("PC-main", now=100,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        # renew_lease 内部重算 expires_at=now+LEASE_TTL_S——签名 payload
        # 必须与之一致，才能穿过验签层到达身份绑定层（分层各拦各的）
        now = 200
        p = dict(payload)
        p["renew_count"] = 1
        p["expires_at"] = now + lease_manager.LEASE_TTL_S
        ok, r = lease_manager.renew_lease(
            "PC-main", now=now, pubkeys_path=self.pub_path,
            signature_b64=self._sig(p, key=self.orange))
        self.assertFalse(ok)
        self.assertIn("身份绑定失败", r)

    def test_pc_online_blocks_non_master_claim(self):
        """🔴 PC 在线优先（批98 复验收正语义）：PC 进程内=在线恒真，
        非主控认领=拒绝（含主控代签形态——签发资格与认领资格两闸分立）。"""
        payload = {"task_scope": "*", "holder": "PC-phone",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        ok, r = lease_manager.claim_lease(
            "PC-phone", now=100, pubkeys_path=self.pub_path,
            signature_b64=self._sig(payload))   # PC-main 主控代签，绑定过
        self.assertFalse(ok, "PC 进程内非主控认领被放行=PC 优先没实现")
        self.assertIn("PC 主控在线", r)
        recs = [x for x in self._events()
                if x.get("result") == "pc-online-priority"]
        self.assertTrue(recs, "pc-online-priority 未落事件库")

    def test_master_holder_claim_passes_in_process(self):
        """主控本人认领：PC 进程内放行（源头资格闸正路径）。"""
        payload, sig = self._claim(now=100, holder="PC-main")
        ok, r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=sig)
        self.assertTrue(ok, msg=r)
        self.assertEqual(lease_manager.lease_holder(now=150), "PC-main")

    def test_phone_side_view_offline_allows_master_cosign(self):
        """M7-B2 手机侧副本视角（registry 非空=副本语义）：副本里无主控
        条目=PC 不可达 → 主控代签手机认领放行（「离线交手机」的假想
        数据源；完整实现归 M7-B2，此处只锚视图语义不造假）。"""
        registry = {"orangepi-3b": {"last_seen": 100}}   # 无任何 PC 主控条目
        payload = {"task_scope": "*", "holder": "PC-phone",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        ok, r = lease_manager.claim_lease(
            "PC-phone", now=100, pubkeys_path=self.pub_path,
            signature_b64=self._sig(payload), registry=registry)
        self.assertTrue(ok, msg=r)
        self.assertEqual(lease_manager.lease_holder(now=150), "PC-phone")

    def test_phone_side_view_master_reachable_blocks(self):
        """M7-B2 手机侧副本视角：副本里有主控条目=主控可达 → 非主控认领拒。"""
        registry = {"pc-master": {"last_seen": 100}}
        payload = {"task_scope": "*", "holder": "PC-phone",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        ok, r = lease_manager.claim_lease(
            "PC-phone", now=100, pubkeys_path=self.pub_path,
            signature_b64=self._sig(payload), registry=registry)
        self.assertFalse(ok)
        self.assertIn("PC 主控在线", r)

    def test_production_shape_no_registry_injection(self):
        """🔴 生产形态锚（秘书批98 复验要求，防注入 registry 掩盖差异）：
        不注入 registry 时 _pc_master_online() 恒真（PC 进程内语义），
        非主控认领在本形态必拒——离线放行绝不能发生在生产取数形态。"""
        self.assertIs(lease_manager._pc_master_online(), True)
        payload = {"task_scope": "*", "holder": "PC-phone",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        ok, r = lease_manager.claim_lease(
            "PC-phone", now=100, pubkeys_path=self.pub_path,
            signature_b64=self._sig(payload))
        self.assertFalse(ok)
        self.assertIn("PC 主控在线", r)

    def test_privacy_gate_not_bypassed_by_lease(self):
        """🔴 红线④：S3 任务不因持有租约就能派给非本机（privacy_gate 在
        score_device 内独立生效，租约层不触碰它）。"""
        import agent_state.mesh_scheduler as ms
        entry = {"device": "PC-phone", "online": True, "caps_expired": False,
                 "caps_effective": ["sensor.poll"], "res": {},
                 "reputation": 1.0}
        task = {"cap": "sensor.poll",
                "meta": {"privacy": "S3", "privacy_local_only": True}}
        score, _dev = ms.score_device(entry, task)
        self.assertIsNone(score, msg="S3 任务派给非本机=privacy_gate 被绕过")


class DispatchRightGateTests(unittest.TestCase):
    """批97 派活权闸；批98 fail-closed 收严：无有效租约=拒绝留痕。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.events = os.path.join(self._tmp.name, "e.jsonl")
        lease_manager._set_lease_path(os.path.join(
            self._tmp.name, "claim_lease.json"))
        p = mock.patch.object(hitl_token, "_events_path",
                              return_value=self.events)
        p.start()
        self.addCleanup(p.stop)

    def _events(self):
        if not os.path.isfile(self.events):
            return []
        with open(self.events, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_high_risk_rejected_even_with_lease(self):
        """高危 cap：租约持有者派发也拒绝（确认权不下放实锚）。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               return_value="PC-phone"):
            ok, r = lease_manager.check_dispatch_right(
                "PC-phone", "system.execute", now=100)
        self.assertFalse(ok)
        self.assertIn("确认权只属于持私钥设备", r)
        kinds = [(x["action"], x.get("result"))
                 for x in self._events()]
        self.assertIn(("dispatch_rejected", "high-risk"), kinds)

    def test_fail_closed_on_state_error(self):
        """租约状态判定异常：fail-closed 拒绝。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               side_effect=RuntimeError("db locked")):
            ok, r = lease_manager.check_dispatch_right(
                "PC-main", "sensor.poll", now=100)
        self.assertFalse(ok)
        self.assertIn("fail-closed", r)

    def test_holder_passes_non_high_risk(self):
        """非高危 + 持有效租约：放行（派活权语义）。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               return_value="PC-phone"):
            ok, r = lease_manager.check_dispatch_right(
                "PC-phone", "sensor.poll", now=100)
        self.assertTrue(ok)
        self.assertIn("持有效租约", r)

    def test_no_lease_fail_closed(self):
        """🔴 批98 必改3：非持有者无租约=拒绝（fail-closed，不再放行）。"""
        ok, r = lease_manager.check_dispatch_right(
            "stranger-x", "sensor.poll", now=100)
        self.assertFalse(ok, "无租约设备派活被放行=fail-open")
        self.assertIn("无有效租约", r)
        kinds = [(x["action"], x.get("result"))
                 for x in self._events()]
        self.assertIn(("dispatch_rejected", "no-lease"), kinds)

    def test_notify_push_not_high_risk_but_still_needs_lease(self):
        """notify.push 移出高危表：持有者放行/无租约仍 fail-closed 拒。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               return_value="PC-phone"):
            ok, _r = lease_manager.check_dispatch_right(
                "PC-phone", "notify.push", now=100)
        self.assertTrue(ok, "notify.push 误伤通知类（秘书 P2）")
        ok2, r2 = lease_manager.check_dispatch_right(
            "stranger-x", "notify.push", now=100)
        self.assertFalse(ok2)
        self.assertIn("无有效租约", r2)


class Batch99WiringTests(unittest.TestCase):
    """批99 M7-B 接线锚：dispatch 端点双形态 + auto_dispatch 高危拒 +
    _arbitrate meta 随行（S3 进 privacy_gate）+ lease 路径三级锚修复。
    秘书批98 接线红线：registry/lease 参数绝不从请求体透传——端点
    payload 里出现 registry 键直接无视（不消费）。"""

    @classmethod
    def setUpClass(cls):
        import tempfile
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        cls.tmp_dir = tempfile.mkdtemp(prefix="xj3_b99_")
        cls._orig_reg = MR.MESH_REGISTRY_FILE
        cls._orig_tasks = MS.MESH_TASKS_FILE
        cls._orig_lease = lease_manager._LEASE_FILE
        MR.MESH_REGISTRY_FILE = os.path.join(cls.tmp_dir, "device_mesh.json")
        MS.MESH_TASKS_FILE = os.path.join(cls.tmp_dir, "mesh_tasks.json")
        lease_manager._set_lease_path(os.path.join(
            cls.tmp_dir, "claim_lease.json"))
        import xiaoju3_dashboard as _dash
        _dash._LOCAL_TOKEN_CACHE.update({"tried": True, "token": None})
        cls.c = _dash.app.test_client()
        cls.c.post("/api/mesh/register", json={
            "device": "mock-l0-node",
            "caps": ["notify.push", "timer.cron", "sensor.poll"],
            "res": {"cpu_idle": 75, "mem_free_mb": 1000}})

    @classmethod
    def tearDownClass(cls):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = cls._orig_reg
        MS.MESH_TASKS_FILE = cls._orig_tasks
        lease_manager._set_lease_path(cls._orig_lease)
        hard_rmtree(cls.tmp_dir)

    def test_creator_direct_dispatch_passes_without_device(self):
        """本机 creator 直发（不带 device）：不经租约持有者比对，200。"""
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "notify.push", "payload": {"text": "b99"},
            "idempotency_key": "b99-direct"})
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_cross_device_dispatch_without_lease_403(self):
        """跨端代派（带 device，无租约）：403 + no-lease 理由。"""
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "notify.push", "payload": {"text": "b99"},
            "idempotency_key": "b99-cross", "device": "mock-l0-node"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("无有效租约", r.get_json()["error"])

    def test_high_risk_cap_creator_direct_allowed_hitl_downstream(self):
        """高危 cap 本机 creator 直发：dispatch 层 200——creator 是 HITL
        两阶段确认的合法发起方（确认权源头），租约闸只拦「租约持有者
        派高危」（单元锚 test_high_risk_rejected_even_with_lease 已锚）。"""
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "system.execute", "payload": {}})
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_high_risk_cap_cross_device_403(self):
        """高危 cap 跨端代派（带 device）：端点层 403（高危恒拒留痕）。"""
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "system.execute", "payload": {},
            "device": "mock-l0-node"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("高危操作", r.get_json()["error"])

    def test_registry_key_in_payload_is_ignored(self):
        """接线红线锚：payload 带 registry/lease 键不影响闸判定（不消费）。"""
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "notify.push", "payload": {"text": "b99"},
            "idempotency_key": "b99-inject", "device": "mock-l0-node",
            "registry": {"pc-master": {"last_seen": 1}}})
        self.assertEqual(r.status_code, 403)

    def test_arbitrate_carries_meta_into_privacy_gate(self):
        """S3 声明经 _arbitrate 重派路径也进 privacy_gate（批98 发现的
        fail-open 在此堵死）：非本机设备全出局，任务留 queued。"""
        MR.register("orangepi-3b", ["sensor.poll"],
                    res={"cpu_idle": 80, "mem_free_mb": 1500, "load1": 0.5})
        _ok, task, _c = MS.submit(
            cap="sensor.poll", payload={}, idempotency_key="b99-s3",
            meta={"privacy": "S3"})
        self.assertEqual(task["status"], MS.T_QUEUED,
                         msg="S3 任务被派给非本机=meta 没进 gate")
        self.assertIsNone(task["assigned"])

    def test_auto_dispatch_normal_text_200_with_tasks(self):
        """🔴 批99-R1 e2e 锚（秘书复验实证回归处）：一句话派活正常文本
        → 200 且 tasks 非空——creator 本机直发只判高危，不经跨端代派闸。"""
        r = self.c.post("/api/mesh/auto_dispatch", json={
            "text": "通知我该喝水了", "idempotency_key": "b99r1-auto-ok"})
        j = r.get_json()
        self.assertEqual(j["code"], 200,
                         msg="正常一句话派活被打死=功能回归 %s" % j)
        self.assertTrue(j["data"]["tasks"],
                        msg="可解析任务数为 0=闸把派活打死了")

    def test_auto_dispatch_high_risk_text_403(self):
        """🔴 批99-R1 e2e 锚：高危文本 → 403（确认权不下放，端点级实锚）。"""
        r = self.c.post("/api/mesh/auto_dispatch", json={
            "text": "帮我执行系统重启命令", "idempotency_key": "b99r1-hr"})
        j = r.get_json()
        if r.status_code == 403:
            self.assertIn("高危操作", j["error"])
        else:
            # 规则层没把高危文本解析成高危 cap——诚实路径：tasks 空+200
            # （不装懂）。此时必须没有任务被派出去。
            self.assertEqual(j["code"], 200)
            self.assertEqual(j["data"]["tasks"], [],
                             msg="高危文本解析出任务却没被闸拦=红线失守")
            self.assertEqual(j["data"]["parsed_count"], 0)

    def test_is_high_risk_cap_shared_by_both_endpoints(self):
        """is_high_risk_cap 共用口径锚：两端口同一判定（批99-R1 抽出）。"""
        self.assertTrue(lease_manager.is_high_risk_cap("system.execute"))
        self.assertTrue(lease_manager.is_high_risk_cap("file.delete"))
        self.assertFalse(lease_manager.is_high_risk_cap("notify.push"))
        self.assertFalse(lease_manager.is_high_risk_cap("sensor.poll"))
        self.assertFalse(lease_manager.is_high_risk_cap(None))
        src = __import__("inspect").getsource(lease_manager)
        self.assertIn("def is_high_risk_cap", src)
        # check_dispatch_right 内部必须走共用函数（防两端口口径漂移）
        gate_src = __import__("inspect").getsource(
            lease_manager.check_dispatch_right)
        self.assertIn("is_high_risk_cap", gate_src)

    def test_lease_path_anchor_three_tier(self):
        """lease 路径三级锚（批97 paths.AGENT_STATE_DIR 幽灵属性根治）：
        env 优先，env 清空回退 xiaoju3/模块目录，绝不再 import paths。"""
        import tempfile
        tmp = tempfile.mkdtemp(prefix="b99lp_")
        old_env = os.environ.get("AGENT_STATE_DIR")
        old_file = lease_manager._LEASE_FILE
        try:
            os.environ["AGENT_STATE_DIR"] = tmp
            lease_manager._LEASE_FILE = None
            self.assertEqual(lease_manager._lease_path(),
                             os.path.join(tmp, "claim_lease.json"))
            os.environ.pop("AGENT_STATE_DIR", None)
            lease_manager._LEASE_FILE = None
            p = lease_manager._lease_path()
            self.assertTrue(p.endswith("claim_lease.json"))
            src = __import__("inspect").getsource(
                lease_manager._agent_state_anchor)
            # 锚语句形态（静态锚规范）：锚真取数语句，不锚 docstring 注释
            import re as _re
            body = _re.sub(r'""".*?"""', "", src, flags=_re.DOTALL)
            self.assertNotIn("paths.AGENT_STATE_DIR", body,
                             msg="幽灵属性取数语句回流=批97 坑复发")
            self.assertIn("import xiaoju3 as _x", body)
        finally:
            if old_env is not None:
                os.environ["AGENT_STATE_DIR"] = old_env
            lease_manager._LEASE_FILE = old_file
            from hard_delete import hard_rmtree
            hard_rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
