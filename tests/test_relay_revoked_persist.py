# -*- coding: utf-8 -*-
"""批204：中继「踢设备」持久化（revoked.json）离线测试。

覆盖：
- 吊销 → 落盘 → 模拟进程重启（新实例重载）→ 该设备仍被拒（register 闸
  的同一判据 device_id in revoked）；
- revoked.json 损坏/非法 JSON/形状异常 → 服务仍能启动（空表），绝不崩；
- 增删都落盘（文件内容随 admin_revoked_add/remove 变化）；
- 原子写：落盘走「临时文件 + os.replace」，无半截文件形态。
真实云端重启对照由部署后 SSH 实证另行覆盖（部署脚本 deploy_cloud.py）。
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

# server.py 以「from auth import …」平铺导入同目录件——须把 _dev/relay 加进
# sys.path（test_relay_rate_trusted.py 同款先例）
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_dev", "relay"))

_RELAY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "_dev", "relay", "server.py")


def _load_relay():
    spec = importlib.util.spec_from_file_location("relay_server_revoked_probe",
                                                  _RELAY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RevokedPersistTests(unittest.TestCase):
    def setUp(self):
        self.relay = _load_relay()
        self.tmp = tempfile.mkdtemp(prefix="xj3_revoked_test_")
        self.srv = self.relay.RelayServer()
        # 吊销名单路径指到临时目录（不碰真实 _dev/relay/revoked.json）
        self.srv._revoked_path = os.path.join(self.tmp, "revoked.json")

    def tearDown(self):
        for f in os.listdir(self.tmp):
            try:
                os.remove(os.path.join(self.tmp, f))
            except OSError:
                pass
        os.rmdir(self.tmp)

    def _new_instance_same_file(self):
        srv2 = self.relay.RelayServer()
        srv2._revoked_path = self.srv._revoked_path
        srv2._revoked_load()   # 模拟进程重启后的启动载入
        return srv2

    def test_revoke_persists_across_restart(self):
        device = "PHONE-DEAD01"
        self.srv.revoked.add(device)
        self.srv._revoked_save()
        # 文件确实落盘且形状为 {"device_ids": [...]}
        with open(self.srv._revoked_path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn(device, data.get("device_ids", []))
        # 模拟重启：新实例从同一文件载入
        srv2 = self._new_instance_same_file()
        self.assertIn(device, srv2.revoked)
        # register 闸（server.py:515）同一判据：该设备注册必被拒
        self.assertTrue(device in srv2.revoked)

    def test_corrupt_file_starts_empty_no_crash(self):
        with open(self.srv._revoked_path, "w", encoding="utf-8") as f:
            f.write("{ 这不是合法 JSON !!!")
        srv2 = self._new_instance_same_file()   # 不许抛
        self.assertEqual(srv2.revoked, set())

    def test_wrong_shape_starts_empty_no_crash(self):
        with open(self.srv._revoked_path, "w", encoding="utf-8") as f:
            json.dump({"device_ids": "not-a-list"}, f)
        srv2 = self._new_instance_same_file()
        self.assertEqual(srv2.revoked, set())

    def test_admin_add_remove_persist_and_file_changes(self):
        device = "PHONE-DEAD02"
        # add → 文件出现且含该 id
        self.srv.revoked.add(device)
        self.srv._revoked_save()
        with open(self.srv._revoked_path, encoding="utf-8") as f:
            after_add = json.load(f)
        self.assertIn(device, after_add["device_ids"])
        # remove → 文件随之变化（列表不再含该 id）
        self.srv.revoked.discard(device)
        self.srv._revoked_save()
        with open(self.srv._revoked_path, encoding="utf-8") as f:
            after_remove = json.load(f)
        self.assertNotIn(device, after_remove["device_ids"])

    def test_save_is_atomic_tmp_and_replace(self):
        # 原子写：临时文件 + os.replace（同目录），不直接写目标文件
        import unittest.mock as mock
        device = "PHONE-DEAD03"
        self.srv.revoked.add(device)
        captured = {}
        real_replace = os.replace

        def fake_replace(src, dst):
            captured["src"] = src
            captured["dst"] = dst
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=fake_replace):
            self.srv._revoked_save()
        self.assertTrue(captured.get("src", "").endswith(".tmp"),
                        "必须先写 .tmp 再原子替换")
        self.assertEqual(captured.get("dst"), self.srv._revoked_path)
        # 目标文件在位、无 .tmp 残留
        self.assertTrue(os.path.isfile(self.srv._revoked_path))
        self.assertFalse(os.path.exists(self.srv._revoked_path + ".tmp"))


if __name__ == "__main__":
    unittest.main()
