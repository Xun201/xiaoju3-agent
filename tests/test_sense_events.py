# -*- coding: utf-8 -*-
"""批134 单端多维感知锚：三个新事件源 + 五条安全红线。

红线锚（老板令批134补充）：
- 本地闭环：collect_* 只产 (事件名, delta) 元组，无任何网络调用面
- 物理脱敏：active_window 全链只进程名，无标题字段；键鼠只毫秒数
- 黑名单静默：敏感进程=空事件+驻留计时清零（零痕迹）
- 开关审计：sense_enabled 关 → 三 collect 全部立即空
"""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import proactive


def _now(minute_offset=0):
    base = datetime(2026, 11, 14, 14, 0, 0)
    return base + timedelta(minutes=minute_offset)


class SenseEnabledTests(unittest.TestCase):
    """红线④：总开关读写（proactive_meta 本地存储）。"""

    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(prefix="xj3_sense_"), "p.db")
        self._env = mock.patch.dict(os.environ, {"XIAOJU3_PROACTIVE_DB_PATH": self.db})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_default_on(self):
        self.assertTrue(proactive.get_sense_enabled())

    def test_set_off_then_on(self):
        self.assertTrue(proactive.set_sense_enabled(False))
        self.assertFalse(proactive.get_sense_enabled())
        self.assertTrue(proactive.set_sense_enabled(True))
        self.assertTrue(proactive.get_sense_enabled())
        row = sqlite3.connect(self.db).execute(
            "SELECT value FROM proactive_meta WHERE key='sense_enabled'"
        ).fetchone()
        self.assertEqual(row[0], "1")

    def test_off_collectors_return_empty(self):
        """开关关：三个 collect 立即空数组（红线④），且 env 积压被静默清。"""
        import heartbeat
        proactive.set_sense_enabled(False)
        heartbeat.recent_env_changes.append("binary_sensor.door off->on")
        self.assertEqual(proactive.collect_active_window_event(_now()), [])
        self.assertEqual(proactive.collect_system_idle_event(_now()), [])
        self.assertEqual(proactive.collect_env_change_event(_now()), [])
        self.assertEqual(heartbeat.recent_env_changes, [])


class ActiveWindowTests(unittest.TestCase):
    """活跃窗口事件：进程名级 + 驻留计时 + 敏感/自身零痕迹（红线②③）。"""

    def setUp(self):
        proactive.reset_aw_state()

    def tearDown(self):
        proactive.reset_aw_state()

    def _with(self, proc, sensitive=False):
        patches = [
            mock.patch("desktop_tools._foreground_proc", lambda: proc),
            mock.patch("desktop_tools.is_sensitive_proc", lambda p: sensitive),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_first_seen_no_event_then_dwell_fires_once(self):
        self._with("code.exe")
        self.assertEqual(proactive.collect_active_window_event(_now(0)), [])
        self.assertEqual(proactive.collect_active_window_event(_now(10)), [])   # 10min 未到
        ev = proactive.collect_active_window_event(_now(31))
        self.assertEqual(ev, [("active_window", proactive.EVENT_DELTAS["active_window"])])
        # 同一会话只报一次
        self.assertEqual(proactive.collect_active_window_event(_now(40)), [])

    def test_window_switch_resets_dwell(self):
        self._with("code.exe")
        proactive.collect_active_window_event(_now(0))
        self._with("explorer.exe")
        self.assertEqual(proactive.collect_active_window_event(_now(40)), [])   # 换窗重置
        self.assertEqual(proactive._aw_state["proc"], "explorer.exe")

    def test_sensitive_proc_zero_trace(self):
        """红线③：敏感进程=空事件+计时清零，连会话状态都不留。"""
        self._with("keepass.exe", sensitive=True)
        self.assertEqual(proactive.collect_active_window_event(_now(0)), [])
        self.assertEqual(proactive._aw_state, {"proc": "", "since": None, "fired": False})

    def test_self_window_no_event(self):
        self._with("xiaoju3.exe")
        proactive.collect_active_window_event(_now(0))
        self.assertEqual(proactive.collect_active_window_event(_now(31)), [])
        self.assertEqual(proactive._aw_state["proc"], "")

    def test_no_title_anywhere(self):
        """红线②：事件元组与驻留状态均无标题字段（标题连读都不读）。"""
        self._with("code.exe")
        proactive.collect_active_window_event(_now(0))
        ev = proactive.collect_active_window_event(_now(31))
        for e in ev:
            self.assertNotIsInstance(e, str)
            self.assertTrue(all(not isinstance(x, str) or x.isdigit()
                                for x in e[1:]))   # 只有数值 delta
        self.assertEqual(set(proactive._aw_state.keys()), {"proc", "since", "fired"})


class SystemIdleTests(unittest.TestCase):
    """键鼠闲置事件：GetLastInputInfo 秒数级（红线②，无钩子）。"""

    def test_idle_over_threshold_fires(self):
        with mock.patch.object(proactive, "_get_idle_seconds_real",
                               return_value=2000):
            self.assertEqual(proactive.collect_system_idle_event(_now()),
                             [("system_idle", proactive.EVENT_DELTAS["system_idle"])])

    def test_active_no_event(self):
        with mock.patch.object(proactive, "_get_idle_seconds_real",
                               return_value=120):
            self.assertEqual(proactive.collect_system_idle_event(_now()), [])

    def test_api_unavailable_no_event(self):
        with mock.patch.object(proactive, "_get_idle_seconds_real",
                               return_value=None):
            self.assertEqual(proactive.collect_system_idle_event(_now()), [])


class EnvChangeTests(unittest.TestCase):
    """HA 环境变化事件：heartbeat 本地 diff → 引擎积压消费。"""

    def setUp(self):
        import heartbeat
        del heartbeat.recent_env_changes[:]

    def tearDown(self):
        import heartbeat
        del heartbeat.recent_env_changes[:]

    def test_heartbeat_collect_door_flip(self):
        import heartbeat
        prev = [{"entity_id": "binary_sensor.door", "state": "off"}]
        curr = [{"entity_id": "binary_sensor.door", "state": "on"}]
        out = heartbeat._collect_env_changes(prev, curr)
        self.assertEqual(out, ["binary_sensor.door off->on"])

    def test_heartbeat_collect_no_prev_no_flip(self):
        import heartbeat
        curr = [{"entity_id": "binary_sensor.door", "state": "on"}]
        self.assertEqual(heartbeat._collect_env_changes([], curr), [])

    def test_heartbeat_collect_temp_drop(self):
        import heartbeat
        prev = [{"entity_id": "sensor.temperature", "state": "26.5"}]
        curr = [{"entity_id": "sensor.temperature", "state": "22.0"}]
        self.assertEqual(heartbeat._collect_env_changes(prev, curr),
                         ["sensor.temperature 骤降 4.5℃"])

    def test_heartbeat_collect_small_drop_ignored(self):
        import heartbeat
        prev = [{"entity_id": "sensor.temperature", "state": "23.0"}]
        curr = [{"entity_id": "sensor.temperature", "state": "22.0"}]
        self.assertEqual(heartbeat._collect_env_changes(prev, curr), [])

    def test_env_event_drains_backlog(self):
        import heartbeat
        heartbeat.recent_env_changes.append("binary_sensor.motion off->on")
        ev = proactive.collect_env_change_event(_now())
        self.assertEqual(ev, [("env_change", proactive.EVENT_DELTAS["env_change"])])
        self.assertEqual(heartbeat.recent_env_changes, [])

    def test_no_backlog_no_event(self):
        self.assertEqual(proactive.collect_env_change_event(_now()), [])


class WireIntoEngineTests(unittest.TestCase):
    """_collect_events 接线锚：三源进引擎事件列表（mock 探针，不动 DB）。"""

    def test_collect_events_includes_new_sources(self):
        import xiaoju3
        tmp = tempfile.mkdtemp(prefix="xj3_wire_")
        fakes = [
            ("proactive.collect_active_window_event",
             lambda now: [("active_window", 0.25)]),
            ("proactive.collect_system_idle_event",
             lambda now: [("system_idle", 0.15)]),
            ("proactive.collect_env_change_event",
             lambda now: [("env_change", 0.2)]),
        ]
        with mock.patch.object(xiaoju3, "AGENT_STATE_DIR", tmp), \
             mock.patch("paths.DATA_ROOT", tmp), \
             mock.patch.multiple(proactive, collect_active_window_event=fakes[0][1],
                                 collect_system_idle_event=fakes[1][1],
                                 collect_env_change_event=fakes[2][1]):
            events = proactive._collect_events(_now())
        names = [e[0] for e in events]
        for n in ("active_window", "system_idle", "env_change"):
            self.assertIn(n, names)

    def test_collect_events_probe_error_audited(self):
        """#316 自我适用延续：新探针炸了 → proactive_log 记 error 不静默。"""
        import xiaoju3
        tmp = tempfile.mkdtemp(prefix="xj3_wire_err_")
        db = os.path.join(tmp, "proactive.db")
        def boom(now):
            raise RuntimeError("boom-sense")
        with mock.patch.object(xiaoju3, "AGENT_STATE_DIR", tmp), \
             mock.patch("paths.DATA_ROOT", tmp), \
             mock.patch.dict(os.environ, {"XIAOJU3_PROACTIVE_DB_PATH": db}), \
             mock.patch.object(proactive, "collect_system_idle_event", boom):
            proactive._collect_events(_now())
        row = sqlite3.connect(db).execute(
            "SELECT reason FROM proactive_log WHERE decision='error'"
            " ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row)
        self.assertIn("system_idle:", row[0])


if __name__ == "__main__":
    unittest.main()
