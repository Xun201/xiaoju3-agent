# -*- coding: utf-8 -*-
"""批204（云中继一键部署）离线测试——假 SSH 执行器，绝不真连外部服务器。

覆盖：
- 编排九步全通过（命令含 sudo -n、旧文件备份、unit 内容、ufw 未启用警告路径）；
- 失败回滚两形态：依赖安装失败（服务未配置→无回滚动作）、健康检查失败
  （服务已配置→必须 systemctl stop/disable 回滚）；错误带步骤名+原文尾巴；
- 非 Ubuntu/Debian → 人话拒绝；
- 密码卫生：密码不进任何命令、步骤详情、错误文本、status 返回体；
- 文件随包解析：relay_cloud_file('server.py') 与 _dev/relay/server.py 一致；
- 端点：/api/relay_cloud/deploy（桩掉真实部署）→ status → done；
  /api/relay_cloud/pairing 签发 url 指到用户服务器（fp 空=手机 TOFU 照常）。
未覆盖（如实挂账）：真实云服务器端到端部署（需一台真机+凭据）、paramiko
真实连接、真机手机扫配对码连接。
"""
import json
import os
import sys
import tempfile
import time
import unittest

sys_path_fix = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys_path_fix not in sys.path:
    sys.path.insert(0, sys_path_fix)

import relay_deploy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PWD = "S3cret!Pass-測試"


def _make_fake(script=None):
    ex = relay_deploy.FakeExecutor(script=script or [])
    orig_sleep = relay_deploy.time.sleep
    relay_deploy.time.sleep = lambda s: None   # 测试零等待
    return ex, orig_sleep


def _restore_sleep(orig):
    relay_deploy.time.sleep = orig


class DeploySuccessTests(unittest.TestCase):
    def test_nine_steps_success(self):
        ex, orig = _make_fake(script=[
            ("$ID", (0, "ubuntu\n", "")),
            ("ufw status", (0, "Status: inactive", "")),
            ("/health", (0, '{"ok": true, "service": "rs1-relay"}', "")),
        ])
        steps = []

        def on_step(i, state, detail):
            steps.append((i, state, detail))

        result = relay_deploy.deploy_relay(
            "203.0.113.10", "ubuntu", server_port=8443, password=PWD,
            executor=ex, on_step=on_step)
        _restore_sleep(orig)
        self.assertTrue(result["ok"])
        self.assertEqual(result["address"], "wss://203.0.113.10:8443")
        # 九步全 done
        dones = [s for s in steps if s[1] == "done"]
        self.assertEqual(len(dones), 9)
        # 程序文件真上传且与随包件一致
        with open(relay_deploy.relay_cloud_file("server.py"), "rb") as fh:
            self.assertEqual(ex.files.get("/opt/xiaoju3-relay/server.py"),
                             fh.read())
        self.assertIn("/opt/xiaoju3-relay/auth.py", ex.files)
        # unit 内容：解释器/端口/自启
        unit = ex.files.get("__stdin_last__", "")
        self.assertIn("ExecStart=/usr/bin/python3 /opt/xiaoju3-relay/server.py "
                      "--host 0.0.0.0 --port 8443", unit)
        self.assertIn("User=ubuntu", unit)
        self.assertIn("Restart=always", unit)
        # 幂等：旧文件先备份
        self.assertTrue(any("server.py.bak-" in c for c in ex.commands))
        # 证书 SAN 含用户地址与 localhost
        self.assertTrue(any("subjectAltName=DNS:localhost,IP:127.0.0.1,IP:203.0.113.10"
                            in c for c in ex.commands))
        # ufw 未启用 → 警告路径（不执行 allow）
        self.assertFalse(any("ufw allow" in c for c in ex.commands))
        self.assertTrue(any("安全组" in d for (_, _, d) in steps))
        # 密码卫生：任何命令/步骤详情都不含密码
        blob = "\n".join(ex.commands) + "\n" + "\n".join(d for (_, _, d) in steps)
        self.assertNotIn(PWD, blob)
        self.assertTrue(ex.connect_called)
        self.assertTrue(ex.closed)

    def test_domain_host_san(self):
        ex, orig = _make_fake(script=[
            ("$ID", (0, "ubuntu\n", "")),
            ("ufw status", (0, "Status: active", "")),
            ("/health", (0, '{"ok": true}', "")),
        ])
        result = relay_deploy.deploy_relay(
            "relay.example.com", "root", server_port=9443, password=PWD,
            executor=ex)
        _restore_sleep(orig)
        self.assertTrue(result["ok"])
        self.assertTrue(any("subjectAltName=DNS:localhost,IP:127.0.0.1,"
                            "DNS:relay.example.com" in c for c in ex.commands))
        self.assertTrue(any("ufw allow 9443/tcp" in c for c in ex.commands))
        self.assertIn("wss://relay.example.com:9443", result["address"])


class DeployFailureTests(unittest.TestCase):
    def test_apt_fail_reports_step_and_raw(self):
        ex, orig = _make_fake(script=[
            ("$ID", (0, "ubuntu\n", "")),
            ("apt-get install", (1, "", "E: Unable to locate package python3-aiohttp")),
        ])
        try:
            relay_deploy.deploy_relay("203.0.113.10", "ubuntu", password=PWD,
                                      executor=ex)
            self.fail("必须抛 DeployError")
        except relay_deploy.DeployError as e:
            self.assertEqual(e.step_name, "安装依赖")
            self.assertIn("Unable to locate package", str(e))
        _restore_sleep(orig)
        # 服务未配置 → 无回滚动作
        self.assertFalse(any("systemctl stop" in c for c in ex.commands))

    def test_health_fail_rolls_back_service(self):
        ex, orig = _make_fake(script=[
            ("$ID", (0, "ubuntu\n", "")),
            ("ufw status", (0, "Status: active", "")),
            ("apt-get install", (0, "", "")),
            ("/health", (0, "curl: (7) Failed to connect", "")),
        ])
        try:
            relay_deploy.deploy_relay("203.0.113.10", "ubuntu", password=PWD,
                                      executor=ex)
            self.fail("必须抛 DeployError")
        except relay_deploy.DeployError as e:
            self.assertEqual(e.step_name, "健康检查")
            self.assertIn("curl: (7)", str(e))
        _restore_sleep(orig)
        # 已配置服务 → 必须回滚
        self.assertTrue(any("systemctl stop xiaoju-relay" in c for c in ex.commands))
        self.assertTrue(any("systemctl disable xiaoju-relay" in c for c in ex.commands))

    def test_non_ubuntu_rejected(self):
        ex, orig = _make_fake(script=[("$ID", (0, "centos\n", ""))])
        try:
            relay_deploy.deploy_relay("203.0.113.10", "ubuntu", password=PWD,
                                      executor=ex)
            self.fail("必须抛 DeployError")
        except relay_deploy.DeployError as e:
            self.assertIn("Ubuntu 22.04/24.04", str(e))
        _restore_sleep(orig)

    def test_password_never_in_error_text(self):
        ex, orig = _make_fake(script=[
            ("$ID", (0, "ubuntu\n", "")),
            ("apt-get install", (1, "", "boom")),
        ])
        try:
            relay_deploy.deploy_relay("203.0.113.10", "ubuntu", password=PWD,
                                      executor=ex)
            self.fail("必须抛 DeployError")
        except relay_deploy.DeployError as e:
            self.assertNotIn(PWD, str(e))
        _restore_sleep(orig)


class BundledFileTests(unittest.TestCase):
    def test_relay_files_resolve_and_match_dev(self):
        for name in ("server.py", "auth.py"):
            path = relay_deploy.relay_cloud_file(name)
            self.assertTrue(os.path.isfile(path), path)
            dev = os.path.join(ROOT, "_dev", "relay", name)
            with open(path, "rb") as a, open(dev, "rb") as b:
                self.assertEqual(a.read(), b.read(),
                                 "随包件与 _dev/relay/%s 不一致（漂移）" % name)

    def test_service_unit_template(self):
        unit = relay_deploy.build_service_unit(8443, "deploy")
        self.assertIn("User=deploy", unit)
        self.assertIn("WantedBy=multi-user.target", unit)


class DashboardDeployEndpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_rcdeploy_")
        self._sec_file = os.path.join(self.tmp, "secret.key")
        with open(self._sec_file, "wb") as fh:
            fh.write(b"a1b2c3d4" * 8)
        self._orig_secret_env = os.environ.get("XIAOJU3_TUNNEL_SECRET")
        os.environ["XIAOJU3_TUNNEL_SECRET"] = self._sec_file
        import xiaoju3_dashboard as dashboard
        self.dashboard = dashboard
        self.client = dashboard.app.test_client()

    def tearDown(self):
        import xiaoju3_dashboard as dashboard
        with dashboard._DEPLOY_JOBS_LOCK:
            dashboard._DEPLOY_JOBS.clear()
        if self._orig_secret_env is None:
            os.environ.pop("XIAOJU3_TUNNEL_SECRET", None)
        else:
            os.environ["XIAOJU3_TUNNEL_SECRET"] = self._orig_secret_env
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_deploy_job_lifecycle_and_secret_hygiene(self):
        import xiaoju3_dashboard as dashboard
        import relay_deploy
        seen = {}

        def fake_deploy(host, username, server_port=8443, ssh_port=22,
                        password=None, key_path=None, executor=None,
                        on_step=None, log=None):
            seen["password"] = password
            for i, name in enumerate(relay_deploy.STEP_NAMES):
                on_step(i, "done", "")
            return {"ok": True, "address": "wss://my.example.com:8443"}

        orig = relay_deploy.deploy_relay
        relay_deploy.deploy_relay = fake_deploy
        try:
            r = self.client.post("/api/relay_cloud/deploy", json={
                "host": "my.example.com", "username": "ubuntu",
                "password": PWD, "server_port": 8443})
            self.assertEqual(r.status_code, 200)
            job_id = r.get_json()["data"]["job_id"]
            # 轮询至完成（后台线程瞬时完成）
            deadline = time.time() + 5
            data = None
            while time.time() < deadline:
                rs = self.client.get("/api/relay_cloud/deploy/status?job_id="
                                     + job_id)
                data = rs.get_json()["data"]
                if data["done"]:
                    break
                time.sleep(0.05)
            self.assertTrue(data["done"])
            self.assertTrue(data["ok"])
            self.assertEqual(data["address"], "wss://my.example.com:8443")
            self.assertEqual(seen["password"], PWD)
            # 密码卫生：status 返回体全文不含密码
            self.assertNotIn(PWD, json.dumps(data))
        finally:
            relay_deploy.deploy_relay = orig

    def test_deploy_validation(self):
        r = self.client.post("/api/relay_cloud/deploy", json={"host": ""})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/relay_cloud/deploy", json={"host": "x"})
        self.assertEqual(r.status_code, 400)   # 密码/密钥二选一

    def test_pairing_payload_targets_user_server(self):
        r = self.client.post("/api/relay_cloud/pairing",
                             json={"host": "my.example.com",
                                   "server_port": 8443})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertEqual(d["url"], "wss://my.example.com:8443")
        self.assertTrue(d["device_id"].startswith("PHONE-"))
        self.assertEqual(d["fp"], "")
        # token 与签发同源可验证
        import tunnel_client as tc
        secret = tc.read_master_secret_file(tc.resolve_master_secret_path(
            {"XIAOJU3_TUNNEL_SECRET": self._sec_file}))
        self.assertEqual(tc.derive_register_token(secret, d["device_id"]),
                         d["token"])


if __name__ == "__main__":
    unittest.main()
