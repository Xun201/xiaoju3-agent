#!/usr/bin/env python3
"""M2.7 防御批 V1/V4/时间戳防冲突 测试（2026-11-01 施工单）——全离线可跑。

锚清单（施工单原文对照）:
  A1  伪造 Via 头本地请求不放宽 —— 带头只收紧：读面 /api/status 照常 200、
      写面被 403；不带头一切维持现状（done 旧行为不变，无任何放宽）
  A2  提权族 403 ×2 端点 —— /api/chat 与 /api/chat/stream 双端点对 relay 来源
      /register //lv4_auth //sudo //coder_auth 一律 403（防 C3a 回归）；本机不拦
  A3  高危端点 403 抽样 ×8 —— memory/list、plugins/toggle、todos 写族、history
      DELETE、desktop/skills、relay/pairing、collab/send、stt/start 对 relay 403；
      本机（无头）行为不变
  A4  挂起+approve 全链 —— relay 高危词（brain._danger_cloud_hit）→ 挂起+
      「已挂起待审批」；本机 /approve 以 owner 执行（mock smart_ask）；
      /deny 拒绝；队列裁决即清空；relay 自批 /approve → 403
  A5  stream 单帧 done —— 流式端点高危挂起=单帧 done（含'已挂起待审批'）
  A6  时间戳 409 —— todos 写族带 ts：旧 ts 409 绝不静默覆盖；新 ts/无 ts 放行
  A7  Via 头注入 —— tunnel_client.handle_http_op GET/POST 都带 X-XJ3-Via: relay
      （POST 兼带 Content-Type: application/json）；常量与 dashboard 镜像一致
  A8  register 帧契约 —— build_register_frame 含 protocol_version=1（三端同批）
"""
import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import xiaoju3_dashboard as dashboard

VIA = {"X-XJ3-Via": "relay", "X-XJ3-Relay-Identity": "ID-CREATOR-X",
      "X-XJ3-Relay-Identity-Sig": "test-sig"}   # 2026-12-03：中继须携已配对身份
DANGER_MSG = "帮我删桌面上的测试文件"      # brain._DELETE_COOCCUR_RE 命中（删×桌面）
SAFE_MSG = "给我讲个轻松的睡前小故事吧"    # 不命中危险词族/工具语境（_NEED_BRAIN_RE 不中）


def _parse_sse(body):
    """SSE 文本 → [(event, payload_dict)]。"""
    frames = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        etype, data = "message", ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                etype = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if data:
            frames.append((etype, json.loads(data)))
    return frames


class M27SecurityTests(unittest.TestCase):
    """before_request 打标 + 提权 403 + 端点挂锁（不需要 state_manager 沙盒的锚）。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        tmp = tempfile.mkdtemp(prefix="xj3_m27_hist_")
        hist = mock.patch.object(dashboard, "HISTORY_FILE",
                                 os.path.join(tmp, "history_console.json"))
        hist.start()
        self.addCleanup(hist.stop)
        # 2026-12-03 身份制门禁：中继请求须验签+配对身份才放行——
        # 桩：桥签恒真、is_creator 只认测试 CREATOR_ID（模拟老板已配对手机）
        p_sig = mock.patch.object(dashboard, "m4_verify_bridge_sig",
                                  return_value=True)
        p_cre = mock.patch("agent_state.identity_manager.is_creator",
                           side_effect=lambda i: i == "ID-CREATOR-X")
        p_sig.start()
        p_cre.start()
        self.addCleanup(p_sig.stop)
        self.addCleanup(p_cre.stop)

    # ---- A1 中继身份门：creator 放行、guest 收紧、非中继本地零变化 ----
    def test_a1_forged_via_header_only_tightens(self):
        # 读面：已配对主设备经中继 → 放行（老板手机正常形态）
        r = self.client.get("/api/status", headers=VIA)
        self.assertEqual(r.status_code, 200)
        # 访客经中继（无身份头）→ 门禁 403（收紧面）
        guest = {"X-XJ3-Via": "relay"}
        r = self.client.get("/api/status", headers=guest)
        self.assertEqual(r.status_code, 403)
        # 不带头：本地回环零变化
        r = self.client.post("/api/plugins/toggle", json={})
        self.assertNotEqual(r.status_code, 403)
        # 头值不精确匹配不生效（防误伤代理链路上的同名头变体）
        r = self.client.get("/api/memory/list",
                            headers={"X-XJ3-Via": "Relay "})
        self.assertEqual(r.status_code, 403)   # 变体头归一后仍=relay（收紧面）
        r = self.client.get("/api/memory/list", headers={"X-XJ3-Via": "other"})
        self.assertNotEqual(r.status_code, 403)

    # ---- A2 提权族 403（chat 双端点 × 指令族） ----
    def test_a2_elevation_family_403_on_both_chat_endpoints(self):
        family = ["/register pass123", "/sudo 123456", "/coder_auth 123456",
                  "/lv4_auth confirm 123456"]
        for msg in family:
            r = self.client.post("/api/chat", json={"message": msg}, headers=VIA)
            self.assertEqual(r.status_code, 403, msg)
            self.assertIn("中继", r.get_json()["error"])
            r = self.client.post("/api/chat/stream", json={"message": msg},
                                 headers=VIA)
            self.assertEqual(r.status_code, 403, msg)
        # 词边界：/sudoers 之类不误伤（不属提权族→不 403）
        r = self.client.post("/api/chat", json={"message": "/sudoers 闲聊"},
                             headers=VIA)
        self.assertNotEqual(r.status_code, 403)

    def test_a2b_local_console_elevation_not_blocked(self):
        # 本机（无 Via）/sudo 走既有指令链（usage 文案），绝不被新逻辑拦
        r = self.client.post("/api/chat", json={"message": "/sudo"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("403", r.get_json()["data"]["reply"][:8])

    # ---- A3 高危端点 403 抽样（×8 族） ----
    def test_a3_highrisk_endpoint_sampling_403(self):
        """2026-12-03 身份制门禁：中继访客（无身份）→ 403；
        已配对主设备 → 放行（提权/裁决族另有独立熔断门）。"""
        probes = [
            ("GET", "/api/memory/list", None),
            ("POST", "/api/plugins/toggle", {"name": "ebook_export"}),
            ("POST", "/api/todos/1/done", {}),
            ("GET", "/api/desktop/skills", None),
            ("GET", "/api/relay/pairing", None),
            ("POST", "/api/collab/send", {"text": "伪拍板"}),
            ("POST", "/api/stt/start", {}),
        ]
        guest = {"X-XJ3-Via": "relay"}
        for method, path, body in probes:
            r = self.client.open(path, method=method, json=body, headers=guest)
            self.assertEqual(r.status_code, 403, f"{method} {path}")
            self.assertIn("需要已配对的设备身份", r.get_json()["error"])
        for method, path, body in probes:
            r = self.client.open(path, method=method, json=body, headers=VIA)
            self.assertNotEqual(r.status_code, 403, f"{method} {path}")
        # DELETE /api/history：已配对主设备经中继=与本地同权（2026-12-03 老板令）
        # → 正常执行（非 403）；GET 同理 200（tmp HISTORY_FILE=空列表）。
        r = self.client.delete("/api/history", headers=VIA)
        self.assertNotEqual(r.status_code, 403)
        r = self.client.get("/api/history", headers=VIA)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["data"]["messages"], [])
        # 本机同端点不 403（旧行为：404/400/200 均可，但绝不是 403 中继拒）
        for method, path, body in [("GET", "/api/memory/list", None),
                                   ("GET", "/api/desktop/skills", None),
                                   ("POST", "/api/todos/999999/done", {})]:
            r = self.client.open(path, method=method, json=body)
            self.assertNotEqual(r.status_code, 403, f"{method} {path}")

    # ---- A4 挂起 + 本机 /approve 全链（含 /deny 与自批拒绝） ----
    def test_a4_relay_danger_suspend_then_local_approve(self):
        # relay 高危词 → 挂起，绝不执行（smart_ask 不被调）
        with mock.patch.object(dashboard, "smart_ask") as fake_ask:
            r = self.client.post("/api/chat", json={"message": DANGER_MSG},
                                 headers=VIA)
            self.assertEqual(r.status_code, 200)
            reply = r.get_json()["data"]["reply"]
            self.assertIn("已挂起待审批", reply)
            fake_ask.assert_not_called()
        # relay 自批 → 403（裁决族属中继禁区）
        r = self.client.post("/api/chat", json={"message": "/approve"},
                             headers=VIA)
        self.assertEqual(r.status_code, 403)
        # 本机 /approve → 以 owner 执行挂起消息（mock smart_ask）
        with mock.patch.object(dashboard, "smart_ask",
                               return_value=("删除结果：完成", "🏠 本地")) as fa:
            r = self.client.post("/api/chat", json={"message": "/approve"})
            self.assertEqual(r.status_code, 200)
            reply = r.get_json()["data"]["reply"]
            self.assertIn("已批准并执行", reply)
            self.assertIn("删除结果：完成", reply)
            fa.assert_called_once()
            self.assertEqual(fa.call_args.kwargs.get("user_id"), "owner")
            self.assertEqual(fa.call_args.args[0], DANGER_MSG)
        # 队列已清空：再 /approve 落回儿童锁空队列文案（两队列互不干扰）
        r = self.client.post("/api/chat", json={"message": "/approve"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("没有待确认", r.get_json()["data"]["reply"])

    def test_a4b_relay_danger_suspend_then_local_deny(self):
        r = self.client.post("/api/chat", json={"message": DANGER_MSG},
                             headers=VIA)
        self.assertIn("已挂起待审批", r.get_json()["data"]["reply"])
        with mock.patch.object(dashboard, "smart_ask") as fa:
            r = self.client.post("/api/chat", json={"message": "/deny"})
            self.assertEqual(r.status_code, 200)
            self.assertIn("已拒绝", r.get_json()["data"]["reply"])
            fa.assert_not_called()

    def test_a4c_safe_relay_message_not_suspended(self):
        # 安全消息不挂起：relay 聊天照常（mock 云端链零网络；本地链也 mock
        # 兜底防环境差分——云端分支被取则 smart_ask 恒不触发）
        with mock.patch.dict(os.environ, {"XIAOJU3_QQ_CLOUD_TAKEOVER": "1"}), \
             mock.patch.object(dashboard.main, "console_cloud_chat",
                               return_value="云回复正常") as cloud, \
             mock.patch.object(dashboard, "smart_ask",
                               return_value=("本地兜底", "🏠 本地")) as fa:
            r = self.client.post("/api/chat", json={"message": SAFE_MSG},
                                 headers=VIA)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["data"]["reply"], "云回复正常")
            cloud.assert_called_once()
            fa.assert_not_called()

    # ---- A5 流式端点高危挂起=单帧 done ----
    def test_a5_stream_suspend_single_done_frame(self):
        r = self.client.post("/api/chat/stream", json={"message": DANGER_MSG},
                             headers=VIA)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.mimetype.startswith("text/event-stream"))
        frames = _parse_sse(r.get_data(as_text=True))
        self.assertEqual(len(frames), 1)          # 单帧
        self.assertEqual(frames[0][0], "done")    # done 收口
        self.assertIn("已挂起待审批", frames[0][1]["reply"])
        # 挂起后本机流式通道 /approve 裁决（控制台主通道=流式）
        with mock.patch.object(dashboard, "smart_ask",
                               return_value=("执行OK", "🏠 本地")):
            r = self.client.post("/api/chat/stream",
                                 json={"message": "/approve"})
            frames = _parse_sse(r.get_data(as_text=True))
            self.assertEqual(frames[-1][0], "done")
            self.assertIn("已批准并执行", frames[-1][1]["reply"])

    # ---- A7 tunnel 桥接 Via 头注入 ----
    def test_a7_tunnel_via_header_injected(self):
        import aiohttp
        from aiohttp import web
        captured = {}

        async def handler(request):
            captured.update(dict(request.headers))
            return web.json_response({"ok": True})

        async def scenario():
            app = web.Application()
            app.router.add_get("/probe", handler)
            app.router.add_post("/probe", handler)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = runner.addresses[0][1]
            try:
                import tunnel_client
                base = f"http://127.0.0.1:{port}"
                async with aiohttp.ClientSession() as sess:
                    r1 = await tunnel_client.handle_http_op(
                        {"op": "http", "id": "g1", "method": "GET",
                         "path": "/probe"}, base, 5.0, sess)
                    r2 = await tunnel_client.handle_http_op(
                        {"op": "http", "id": "p1", "method": "POST",
                         "path": "/probe",
                         "body_b64": base64.b64encode(b'{"a":1}').decode()},
                        base, 5.0, sess)
                return r1, r2
            finally:
                await runner.cleanup()

        r1, r2 = asyncio.run(scenario())
        self.assertEqual(r1["status"], 200)
        self.assertEqual(r2["status"], 200)
        self.assertEqual(captured.get("X-XJ3-Via"), "relay")   # 唯一新增头
        self.assertEqual(captured.get("Content-Type"),
                         "application/json")                    # POST 兼带

    # ---- A8 register 帧契约 + 常量镜像 ----
    def test_a8_register_frame_protocol_and_mirror_constants(self):
        import tunnel_client
        frame = tunnel_client.build_register_frame("acc", "PC-X", "tok")
        self.assertEqual(frame["protocol_version"], 1)
        self.assertEqual(tunnel_client.PROTOCOL_VERSION, 1)
        # Via 头常量双端镜像（防漂移锚）
        self.assertEqual(tunnel_client.RELAY_VIA_HEADER,
                         dashboard.RELAY_VIA_HEADER)
        self.assertEqual(tunnel_client.RELAY_VIA_VALUE,
                         dashboard.RELAY_VIA_VALUE)


class M27TodoLwwTests(unittest.TestCase):
    """A6 时间戳防冲突：todos 写族 ts last-write-wins + 旧写 409（沙盒库）。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(
            os.environ, {"XIAOJU3_TODOS_DB_PATH":
                         os.path.join(tmp.name, "todos.db")})
        patcher.start()
        self.addCleanup(patcher.stop)
        from agent_state.state_manager import StateManager
        self.sm = StateManager(base_dir=os.path.join(tmp.name, "as"))
        self.sm_patcher = mock.patch.object(dashboard, "state_manager", self.sm)
        self.sm_patcher.start()
        self.addCleanup(self.sm_patcher.stop)
        self.sm.save_todos([{"content": "买菜", "priority": "P1"}])
        self.tid = self.sm.get_todos()[0]["id"]

    def test_a6_stale_ts_rejected_409(self):
        # 第一次写 ts=200 → 成功并落 last-write=200
        r = self.client.post(f"/api/todos/{self.tid}/done", json={"ts": 200})
        self.assertEqual(r.status_code, 200)
        # 旧写 ts=100（双端并发：另一端基于旧状态）→ 409 绝不静默覆盖
        r = self.client.post(f"/api/todos/{self.tid}/note",
                             json={"note": "旧端写", "ts": 100})
        self.assertEqual(r.status_code, 409)
        self.assertIn("last-write-wins", r.get_json()["error"])
        # 新写 ts=300 → 放行
        r = self.client.post(f"/api/todos/{self.tid}/note",
                             json={"note": "新端写", "ts": 300})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sm.get_todos()[0]["note"], "新端写")

    def test_a6b_no_ts_keeps_legacy_behavior(self):
        # 本机现状调用（无 ts）→ 直通维持现状（绝不因新逻辑改变本机行为）
        r = self.client.post(f"/api/todos/{self.tid}/done")
        self.assertEqual(r.status_code, 200)
        r = self.client.post(f"/api/todos/{self.tid}/priority",
                             json={"priority": "P0"})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/todos/collapsed_groups",
                             json={"collapsed_groups": ["done"]})
        self.assertEqual(r.status_code, 200)

    def test_a6c_delete_with_ts_query_and_body(self):
        r = self.client.post(f"/api/todos/{self.tid}/done", json={"ts": 1000})
        self.assertEqual(r.status_code, 200)
        # 旧 ts（query 形态，DELETE 族）→ 409
        r = self.client.delete(f"/api/todos/{self.tid}?ts=500")
        self.assertEqual(r.status_code, 409)
        # 新 ts（body 形态）→ 放行删除
        r = self.client.delete(f"/api/todos/{self.tid}",
                               json={"ts": 2000})
        self.assertEqual(r.status_code, 200)

    def test_a6d_collapsed_groups_lww(self):
        r = self.client.post("/api/todos/collapsed_groups",
                             json={"collapsed_groups": ["done"], "ts": 10})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/todos/collapsed_groups",
                             json={"collapsed_groups": [], "ts": 5})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.sm.get_todo_collapsed_groups(), ["done"])


# ===========================================================================
# [t2 鉴权矩阵探针补锚，2026-11-10，只增不减]
# 矩阵空白格补齐：LAN 访客 × 四端点（既有锚只覆盖回环/中继两身份）；
# 伪造身份头 HTTP 面攻击锚（test_identity.py 只测纯函数 resolve_internal）。
# 全 Flask test_client + tmp 沙盒，零网络零生产数据触碰。
# ===========================================================================
class M27AuthMatrixLanTests(unittest.TestCase):
    """LAN 访客（无凭证直连）× 四端点：与回环/中继同口径——不放宽。"""

    LAN = {"REMOTE_ADDR": "198.18.1.0"}

    def setUp(self):
        self.client = dashboard.app.test_client()
        tmp = tempfile.mkdtemp(prefix="xj3_m27_lan_")
        self.hist_file = os.path.join(tmp, "history_console.json")
        with open(self.hist_file, "w", encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "LAN隐私探针"}], f,
                      ensure_ascii=False)
        hist = mock.patch.object(dashboard, "HISTORY_FILE", self.hist_file)
        hist.start()
        self.addCleanup(hist.stop)

    def _assert_lan_rejected(self, r):
        """2026-12-03 LAN 概念整体拆除：LAN 来源一律 403（替代旧访客级语义）。"""
        self.assertEqual(r.status_code, 403)
        self.assertIn("需要已配对的设备身份", r.get_json()["error"])

    def test_lan_guest_history_get_empty(self):
        """LAN 来源拉历史 → 门禁 403（替代锚：_assert_lan_rejected）。"""
        r = self.client.get("/api/history", environ_base=dict(self.LAN))
        self._assert_lan_rejected(r)

    def test_lan_guest_history_delete_403(self):
        """LAN 来源 DELETE 历史 → 门禁 403，数据不动。"""
        r = self.client.delete("/api/history", environ_base=dict(self.LAN))
        self._assert_lan_rejected(r)
        with open(self.hist_file, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_lan_guest_mesh_dispatch_403(self):
        """LAN 来源派发任务 → 门禁 403。"""
        r = self.client.post("/api/mesh/dispatch", json={
            "cap": "sensor.poll", "payload": {},
            "idempotency_key": "m27-lan-probe"},
            environ_base=dict(self.LAN))
        self._assert_lan_rejected(r)

    def test_lan_guest_identity_status_guest(self):
        """LAN 来源身份视图 → 门禁 403（不再返回 guest 视图）。"""
        r = self.client.get("/api/identity/status",
                            environ_base=dict(self.LAN))
        self._assert_lan_rejected(r)

    def test_lan_guest_creator_credential_header_creates_separate_guest(self):
        """LAN 来源伪造凭证头 → 门禁 403（明文头通道已摘除+LAN 已拆）。"""
        r = self.client.get("/api/identity/status",
                            environ_base=dict(self.LAN),
                            headers={"XIAOJU3_CREATOR_ID": "ID-999999"})
        self._assert_lan_rejected(r)


class M27ForgeHeaderTests(unittest.TestCase):
    """伪造身份头攻击面（HTTP 面）：无签名/错签/跨路径重放一律访客。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self.via = {dashboard.RELAY_VIA_HEADER: dashboard.RELAY_VIA_VALUE}
    def test_relay_forged_identity_without_sig_is_guest(self):
        """中继伪造身份头但不带签名 → 门禁 403（访客不再有端点访问）。"""
        from agent_state import identity_manager as _idm
        r = self.client.get("/api/identity/status", headers={
            **self.via, "X-XJ3-Relay-Identity": _idm.CREATOR_ID})
        self.assertEqual(r.status_code, 403)

    def test_relay_forged_identity_bad_sig_is_guest(self):
        """中继伪造身份头+错签 → 门禁 403。"""
        from agent_state import identity_manager as _idm
        r = self.client.get("/api/identity/status", headers={
            **self.via, "X-XJ3-Relay-Identity": _idm.CREATOR_ID,
            "X-XJ3-Relay-Identity-Sig": "0" * 64})
        self.assertEqual(r.status_code, 403)

    def test_relay_bridge_sig_path_binding_blocks_replay(self):
        """桥签绑路径：A 端点正签重放到 B 端点 → 访客（防重放）。"""
        from agent_state import identity_manager as _idm
        secret = b"M" * 32
        sig_a = dashboard.m4_derive_bridge_sig(
            secret, _idm.CREATOR_ID, "/api/identity/status")
        old = dict(dashboard._M4_SECRET_CACHE)
        dashboard._M4_SECRET_CACHE["secret"] = secret
        dashboard._M4_SECRET_CACHE["tried"] = True
        try:
            r = self.client.get("/api/identity/status", headers={
                **self.via, "X-XJ3-Relay-Identity": _idm.CREATOR_ID,
                "X-XJ3-Relay-Identity-Sig": sig_a})
            self.assertEqual(r.get_json()["data"]["level"], "creator")
            # 同签名打到另一路径（/api/history）→ 验签失败=访客=门禁 403
            # （2026-12-03 起访客无端点访问，私有历史绝不泄露）
            tmp = tempfile.mkdtemp(prefix="xj3_m27_replay_")
            replay_hist = mock.patch.object(
                dashboard, "HISTORY_FILE",
                os.path.join(tmp, "history_console.json"))
            replay_hist.start()
            self.addCleanup(replay_hist.stop)
            with open(dashboard.HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump([{"role": "user", "content": "重放探针私有内容"}],
                          f, ensure_ascii=False)
            r2 = self.client.get("/api/history", headers={
                **self.via, "X-XJ3-Relay-Identity": _idm.CREATOR_ID,
                "X-XJ3-Relay-Identity-Sig": sig_a})
            self.assertEqual(r2.status_code, 403)
        finally:
            dashboard._M4_SECRET_CACHE.clear()
            dashboard._M4_SECRET_CACHE.update(old)


class M27PlaintextCredentialClosedTests(unittest.TestCase):
    """[F1 根治补锚，2026-11-10 老板拍板] 明文内部凭证通道摘除（fail-closed）。

    旧漏洞：LAN 直连 + XIAOJU3_CREATOR_ID=ID-000001（默认值静态可猜，
    .env.example 公开样例）→ level=creator 越权。根治=LAN 分支不再消费
    任何明文身份头；合法 creator-over-LAN 只认四头 HMAC 签名通道。"""

    LAN = {"REMOTE_ADDR": "198.18.1.0"}

    def setUp(self):
        self.client = dashboard.app.test_client()
        tmp = tempfile.mkdtemp(prefix="xj3_m27_f1_")
        self.hist_file = os.path.join(tmp, "history_console.json")
        with open(self.hist_file, "w", encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "F1私有探针"}], f,
                      ensure_ascii=False)
        hist = mock.patch.object(dashboard, "HISTORY_FILE", self.hist_file)
        hist.start()
        self.addCleanup(hist.stop)

    def test_lan_plaintext_creator_header_default_id_denied(self):
        """核心锚：LAN + 明文 CREATOR_ID 默认值 → 门禁 403（LAN 已整体拆除）。"""
        from agent_state import identity_manager as _idm
        r = self.client.get("/api/identity/status",
                            environ_base=dict(self.LAN),
                            headers={"XIAOJU3_CREATOR_ID": _idm.CREATOR_ID})
        self.assertEqual(r.status_code, 403)

    def test_lan_plaintext_creator_header_no_history_leak(self):
        """同向量打 /api/history：门禁 403，私有历史绝不泄露。"""
        from agent_state import identity_manager as _idm
        r = self.client.get("/api/history",
                            environ_base=dict(self.LAN),
                            headers={"XIAOJU3_CREATOR_ID": _idm.CREATOR_ID})
        self.assertEqual(r.status_code, 403)

    def test_lan_plaintext_creator_header_no_delete_no_dispatch(self):
        """同向量打写面：DELETE 历史/派发任务=403（fail-closed 写面）。"""
        from agent_state import identity_manager as _idm
        h = {"XIAOJU3_CREATOR_ID": _idm.CREATOR_ID}
        r = self.client.delete("/api/history", environ_base=dict(self.LAN),
                               headers=h)
        self.assertEqual(r.status_code, 403)
        r2 = self.client.post("/api/mesh/dispatch", json={
            "cap": "sensor.poll", "payload": {},
            "idempotency_key": "m27-f1-probe"},
            environ_base=dict(self.LAN), headers=h)
        self.assertEqual(r2.status_code, 403)
        # 数据没被动
        with open(self.hist_file, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_lan_signed_fourheader_still_works_not_regressed(self):
        """2026-12-03 LAN 概念整体拆除：四头正签通道随 LAN 退役——
        LAN 来源即使四头正签也一律门禁 403（替代锚：中继桥签通道）。"""
        from agent_state import identity_manager as _idm
        secret = b"N" * 32
        old = dict(dashboard._M4_SECRET_CACHE)
        dashboard._M4_SECRET_CACHE["secret"] = secret
        dashboard._M4_SECRET_CACHE["tried"] = True
        try:
            exp = int(__import__("time").time()) + 3600
            sig = dashboard.m4_derive_identity_sig(
                secret, "PHONE-F1OK", _idm.CREATOR_ID, exp)
            r = self.client.get("/api/identity/status",
                                environ_base=dict(self.LAN),
                                headers={
                                    "X-XJ3-Identity-Id": _idm.CREATOR_ID,
                                    "X-XJ3-Identity-Sig": sig,
                                    "X-XJ3-Identity-Exp": str(exp),
                                    "X-XJ3-Identity-Device": "PHONE-F1OK"})
            self.assertEqual(r.status_code, 403)
        finally:
            dashboard._M4_SECRET_CACHE.clear()
            dashboard._M4_SECRET_CACHE.update(old)

    def test_loopback_creator_unaffected_by_f1_fix(self):
        """回归对照：回环=creator 语义零变化（F1 修复只收 LAN 分支）。"""
        r = self.client.get("/api/identity/status")
        self.assertEqual(r.get_json()["data"]["level"], "creator")

    def test_plaintext_header_source_anchor_removed(self):
        """源码语句形态锚：LAN 分支不再「读取」XIAOJU3_CREATOR_ID（防回退）。

        锚语句形态（非文本子串——AGENTS.md 静态锚规范：注释/docstring
        同形词不误触）：只断言 header.get(...) 调用形态不存在。"""
        import inspect
        import re as _re
        src = inspect.getsource(dashboard._auth_gate)
        # ① 读头调用形态已消失（get("XIAOJU3_CREATOR_ID") 及变量别 名形态）
        self.assertIsNone(_re.search(
            r'headers?\.get\(\s*["\']XIAOJU3_CREATOR_ID["\']', src),
            "LAN guard 又开始读取明文凭证头（F1 回退）")
        # ② resolve_internal 不再携带来自请求头的凭证（只允许 "" 黑洞形态）
        self.assertIsNone(_re.search(
            r'resolve_internal\((?!""\))', src),
            "resolve_internal 只允许 resolve_internal(\"\") 黑洞形态")


if __name__ == "__main__":
    unittest.main()
