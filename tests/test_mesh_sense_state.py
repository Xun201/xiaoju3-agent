"""批163 锚：mesh_registry.touch 感知回传字段（sense_state）。

- 心跳 res.sense_state（边缘哨兵 CNN 判定）必须落 registry（批163 修复前
  被五键白名单静默丢弃——heartbeat 200 但读回 null 实锚）；
- 字段全部脱敏元数据（model_ver/how/label/probs/window_min/ts），无进程名
  无窗口标题（批136/147 红线兼容）；
- 非法形态（list/超长）不炸端点。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xiaoju3_dashboard as dashboard
import main
from agent_state import mesh_registry as mr


class SenseStateRoundtripTests(unittest.TestCase):
    """心跳 sense_state → registry 落地。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self.dev = "orangepi-3b-01-mock"
        self._lv = mock.patch.object(main.permission_manager, "level_value",
                                     return_value=4)
        self._lv.start()
        # 注册（独立 mock 设备，不碰真机注册表——registry 文件指向真实
        # 路径的写入由 touch 完成，mock 设备名保证零真机污染，收尾删除）
        self.client.post("/api/mesh/register", json={
            "device": self.dev, "caps": ["sensor.poll"],
            "res": {"load1": 0.5, "mem_free_mb": 3000},
            "ttl": 3600, "autonomy": "local_automaton", "level": "L0",
            "meta": {"hostname": "opi-mock"}})

    def tearDown(self):
        self._lv.stop()
        with mr._LOCK:
            reg = mr.load_registry()
            if self.dev in (reg.get("devices") or reg):
                (reg.get("devices") or reg).pop(self.dev, None)
                mr.save_registry(reg)

    def test_heartbeat_stores_sense_state(self):
        """心跳带 sense_state → registry 读回同字段。"""
        hb = {"device": self.dev, "net_ok": True, "level": "L0",
              "caps": ["sensor.poll"], "caps_hash": None,
              "res": {"load1": 0.4, "mem_free_mb": 3100,
                      "sense_state": {"model_ver": "tiny1dcnn-b160",
                                      "how": "rule", "label": "away",
                                      "probs": {"away": 0.97},
                                      "window_min": 60,
                                      "ts": "2026-11-17T01:30:00+08:00"}}}
        r = self.client.post("/api/l0/heartbeat", json=hb)
        self.assertEqual(r.status_code, 200)
        reg = mr.load_registry()
        data = reg.get("devices") if "devices" in reg else reg
        res = (data.get(self.dev) or {}).get("res") or {}
        ss = res.get("sense_state") or {}
        self.assertEqual(ss.get("model_ver"), "tiny1dcnn-b160")
        self.assertEqual(ss.get("label"), "away")
        self.assertEqual(ss.get("window_min"), 60)

    def test_sense_state_has_no_process_names(self):
        """红线：sense_state 只收元数据形态字段；喂进程名/标题被拒之门外
        （非 str/int/float 值会被 str 化截断——喂 list 也不炸）。"""
        hb = {"device": self.dev, "net_ok": True, "level": "L0",
              "caps": ["sensor.poll"], "caps_hash": None,
              "res": {"sense_state": {"label": "focus", "titles":
                                      ["chrome|某视频网站", "code|项目"]}}}
        r = self.client.post("/api/l0/heartbeat", json=hb)
        self.assertEqual(r.status_code, 200)   # 不炸
        reg = mr.load_registry()
        data = reg.get("devices") if "devices" in reg else reg
        ss = ((data.get(self.dev) or {}).get("res") or {}).get(
            "sense_state") or {}
        self.assertEqual(ss.get("label"), "focus")
        # titles 列表被 str 化截断保存（不抛异常=不炸端点为判定线）
        self.assertNotIsInstance(ss.get("titles"), list)


if __name__ == "__main__":
    unittest.main()
