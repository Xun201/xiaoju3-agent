# -*- coding: utf-8 -*-
"""契约锚（2026-11-04 第一期工程 P1-1，调研报告任务二冻结方案落地）。

冻结原则：只增不破。
- REST 路由：冻结期内已有路由【不可改名/不可删/不可改方法】；新增路由放行。
- WS/relay 帧：protocol_version 冻结在 1（M2.7"三端同批递增"规则，
  破坏性升级须三端同批，等并行期结束）；帧类型只增不删。
- 任何本文件标红 = 后端契约被破坏，两端（PC/手机）可能静默碎裂。
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------
# REST 路由快照（2026-11-04 从 app.url_map 实测提取，63 条含 /）
# 形态："METHODS 路由"；冻结集合必须全部存在（新增放行）。
# ---------------------------------------------------------------------------
FROZEN_REST_ROUTES = {
    "DELETE /api/history",
    "DELETE /api/todos/<int:todo_id>",
    "GET /",
    "GET /api/balance",
    "GET /api/collab/history",
    "GET /api/desktop/record/status",
    "GET /api/desktop/skills",
    "GET /api/events",
    "GET /api/first_run/installer_report",
    "GET /api/first_run/probes",
    "GET /api/first_run/status",
    "GET /api/ha/devices",
    "GET /api/health",
    "GET /api/history",
    "GET /api/keys",
    "GET /api/memory/list",
    "GET /api/pairing/info",
    "GET /api/persona/state",
    "GET /api/pet_pref",
    "GET /api/plugin_debug",
    "GET /api/plugins",
    "GET /api/proactive/recent",
    "GET /api/relay/pairing",
    "GET /api/settings",
    "GET /api/status",
    "GET /api/todos",
    "GET /api/tts",
    "GET /api/weather",
    "POST /api/attach_upload",
    "POST /api/chat",
    "POST /api/chat/stream",
    "POST /api/collab/send",
    "POST /api/desktop/record/start",
    "POST /api/desktop/record/stop",
    "POST /api/desktop/skills/run",
    "POST /api/doc_attach/clear",
    "POST /api/doc_upload",
    "POST /api/first_run/complete",
    "POST /api/first_run/skip",
    "POST /api/keys",
    "POST /api/knowledge/doc/delete",
    "POST /api/knowledge/doc/remount",
    "POST /api/l0/heartbeat",
    "POST /api/memory/delete",
    "POST /api/persona/manual_mode",
    "POST /api/persona/switch",
    "POST /api/pet_pref",
    "POST /api/plugins/toggle",
    "POST /api/proactive/config",
    "POST /api/screenshot/clear",
    "POST /api/screenshot/stage",
    "POST /api/settings",
    "POST /api/soul/writeback",
    "POST /api/stt/start",
    "POST /api/stt/stop",
    "POST /api/stt/transcribe",
    "POST /api/todos/<int:todo_id>/done",
    "POST /api/todos/<int:todo_id>/note",
    "POST /api/todos/<int:todo_id>/pin",
    "POST /api/todos/<int:todo_id>/priority",
    "POST /api/todos/<int:todo_id>/reopen",
    "POST /api/todos/collapsed_groups",
    "POST /api/tts",
}


def _dashboard_rules():
    import xiaoju3_dashboard

    rules = set()
    for r in xiaoju3_dashboard.app.url_map.iter_rules():
        methods = ",".join(sorted(m for m in r.methods
                                  if m not in ("HEAD", "OPTIONS")))
        rules.add(f"{methods} {r.rule}")
    return rules


class TestRestRouteContract:
    """锚一：REST 路由冻结快照（改名/删路由/改方法=红，新增=绿）。"""

    def test_frozen_routes_all_present(self):
        actual = _dashboard_rules()
        missing = sorted(FROZEN_REST_ROUTES - actual)
        assert not missing, (
            "契约破坏：以下冻结路由被改名/删除/改方法（两端会碎）：\n"
            + "\n".join(missing))

    def test_health_response_shape(self):
        """代表端点响应字段冻结：/api/health 的 status/device/ts。"""
        import xiaoju3_dashboard

        client = xiaoju3_dashboard.app.test_client()
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.get_json()
        for key in ("status", "device", "ts"):
            assert key in body, f"/api/health 冻结字段缺失: {key}"
        assert body["status"] == "ok"


# ---------------------------------------------------------------------------
# WS/relay 帧契约
# ---------------------------------------------------------------------------
class TestRelayProtocolContract:
    """锚二：protocol_version 冻结在 1 + 注册帧字段集 + 帧类型只增不删。"""

    def test_protocol_version_frozen_at_1(self):
        import tunnel_client

        assert tunnel_client.PROTOCOL_VERSION == 1, (
            "protocol_version 升级=破坏性变更，须三端同批递增"
            "（M2.7 规则），禁止单端先动")

    def test_register_frame_carries_version(self):
        import inspect

        import tunnel_client

        src = inspect.getsource(tunnel_client)
        assert '"protocol_version": PROTOCOL_VERSION' in src
        assert '"type": "register"' in src

    def test_pairing_payload_version_frozen(self):
        import xiaoju3_dashboard

        assert xiaoju3_dashboard.RELAY_PAIRING_PAYLOAD_VERSION == 1

    def test_mobile_frame_types_frozen(self):
        """手机端 relayOnFrame 必须仍认识全部 8 种既有帧类型。"""
        src = _read(os.path.join(ROOT, "mobile_app.js"))
        for ftype in ("ping", "pong", "register_ack", "presence",
                      "signal", "relay_data", "error", "delivery_failed"):
            assert f"t === '{ftype}'" in src, f"手机端帧类型缺失: {ftype}"

    def test_protocol_mismatch_gate_on_both_ends(self):
        """PROTOCOL_MISMATCH 显式闸两端都在（版本不兼容=停重连+人话）。"""
        mobile_src = _read(os.path.join(ROOT, "mobile_app.js"))
        assert "PROTOCOL_MISMATCH" in mobile_src
        tunnel_src = _read(os.path.join(ROOT, "tunnel_client.py"))
        assert "PROTOCOL_MISMATCH" in tunnel_src

    def test_network_core_loaded_on_both_ends(self):
        """xj3_network_core.js（配对探测共享层）两端加载链都在。"""
        mobile_src = _read(os.path.join(ROOT, "mobile.html"))
        assert "'xj3_network_core.js'" in mobile_src
        pc_src = _read(os.path.join(ROOT, "index.html"))
        assert "/console/xj3_network_core.js" in pc_src
