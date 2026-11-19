"""批48 / M4：云端一键部署脚本加固的可回归验证（零外网、零真实 SSH）。

背景：_dev/relay/deploy_cloud.py 旧版只上传 server.py，且「重启失败 /
健康检查未过」两条分支只 sys.exit 不回滚。本批 auth.py 新增身份签名
函数，若不同步上传 → 云端 ImportError → systemd 反复拉不起 = 断连事故。
本测试 mock 掉 ssh/scp，验证命令序列与三条硬约束。
"""
import importlib.util
import os
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY = os.path.join(ROOT, "_dev", "relay", "deploy_cloud.py")


def _load():
    spec = importlib.util.spec_from_file_location("m4_deploy_cloud", DEPLOY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DeployGuardTests(unittest.TestCase):
    def setUp(self):
        self.dep = _load()
        # [批172] 健康等待改本机 JSON 解析后单次间隔可调，测试里归零免空等
        self.dep.HEALTH_INTERVAL = 0
        self.dep.HEALTH_ATTEMPTS = 2

    def test_success_path_uploads_both_files_and_checks_both(self):
        calls = []

        def fake_run(cmd, timeout=90):
            calls.append(("run", cmd))
            return 0, ""

        def fake_ssh(cmd, timeout=90):
            calls.append(("ssh", cmd))
            if cmd == "hostname":
                return 0, "relay-host"
            if "BACKUP_OK" in cmd:
                return 0, "BACKUP_OK"
            if "SYNTAX_OK" in cmd:
                return 0, "SYNTAX_OK"
            if "pgrep -af" in cmd:
                return 0, "/usr/bin/python3 server.py --host"
            # [批172] 健康帧改「远端只 curl、本机解析 JSON」：回 json 体即可
            if "/health" in cmd:
                return 0, '{"ok": true, "service": "rs1-relay"}'
            # [批87] #374 断言矩阵新闸：L2 capabilities（现行契约 tier/caps）
            if "/api/capabilities" in cmd:
                return 0, ('{"ok": true, "service": "rs1-relay", "tier": "L2", '
                           '"caps": {"cloud_relay": true, "push": false, '
                           '"search": false}}')
            return 0, ""

        with mock.patch.object(self.dep, "run", fake_run), \
                mock.patch.object(self.dep, "ssh_cmd", fake_ssh):
            self.dep.main()

        uploads = [c[1] for c in calls if c[0] == "run"]
        self.assertEqual(len(uploads), 2)
        self.assertTrue(any("server.py.new" in " ".join(c) for c in uploads))
        self.assertTrue(any("auth.py.new" in " ".join(c) for c in uploads))
        syntax = [c[1] for c in calls if c[0] == "ssh" and "SYNTAX_OK" in c[1]]
        self.assertEqual(len(syntax), 1)
        self.assertIn("server.py", syntax[0])
        self.assertIn("auth.py", syntax[0])
        self.assertTrue(any("/health" in c[1] for c in calls if c[0] == "ssh"),
                        "健康检查未真正下发 /health")

    def test_restart_failure_triggers_real_rollback(self):
        ssh_calls = []

        def fake_run(cmd, timeout=90):
            return 0, ""

        def fake_ssh(cmd, timeout=90):
            ssh_calls.append(cmd)
            if cmd == "hostname":
                return 0, "relay-host"
            if "BACKUP_OK" in cmd:
                return 0, "BACKUP_OK"
            if "SYNTAX_OK" in cmd:
                return 0, "SYNTAX_OK"
            if "pgrep -af" in cmd and "cp " not in cmd:
                return 0, ""            # 重启后没见到进程
            if "HEALTH_OK" in cmd:
                return 0, "HEALTH_OK"
            return 0, ""

        with mock.patch.object(self.dep, "run", fake_run), \
                mock.patch.object(self.dep, "ssh_cmd", fake_ssh), \
                self.assertRaises(SystemExit):
            self.dep.main()
        rollback = [c for c in ssh_calls if ".bak-" in c and "cp " in c]
        self.assertTrue(rollback, "重启失败必须真回滚（cp 备份 + pkill）")
        self.assertTrue(any("pkill -f" in c for c in rollback))

    def test_health_failure_triggers_real_rollback(self):
        ssh_calls = []

        def fake_run(cmd, timeout=90):
            return 0, ""

        def fake_ssh(cmd, timeout=90):
            ssh_calls.append(cmd)
            if cmd == "hostname":
                return 0, "relay-host"
            if "BACKUP_OK" in cmd:
                return 0, "BACKUP_OK"
            if "SYNTAX_OK" in cmd:
                return 0, "SYNTAX_OK"
            if "pgrep -af" in cmd and "cp " not in cmd:
                return 0, "/usr/bin/python3 server.py --host"
            if "HEALTH_OK" in cmd:
                return 0, "curl: (7) Failed to connect"   # 健康检查未过
            return 0, ""

        with mock.patch.object(self.dep, "run", fake_run), \
                mock.patch.object(self.dep, "ssh_cmd", fake_ssh), \
                self.assertRaises(SystemExit):
            self.dep.main()
        self.assertTrue(any(".bak-" in c and "cp " in c and "pkill" in c
                            for c in ssh_calls),
                        "健康检查失败必须真回滚")


if __name__ == "__main__":
    unittest.main()
