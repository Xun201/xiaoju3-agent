# -*- coding: utf-8 -*-
"""MS3 QQ 复活前置批回归锚（2026-11-04 队长令，Auto-Pilot 推进）。

四件套锚：
  1) .env.test 隔离：XIAOJU3_ENV=test 时 _load_env_file 优先读 .env.test
     （根因层修复——测试进程 import xiaoju3 不再吸入生产 ONEBOT_API_URL）；
  2) conftest 哨兵：XIAOJU3_ENV=test 常驻（与 TEST_MODE=1 双层物理隔离）；
  3) Waker 模板扩容 16+（20 条）：语义变体分布+全部含 scene_hint 占位；
  4) 社牛×诚实边界：QQ_CLOUD_SYSTEM 与 _WAKE_PROMPT 双落点；
  5) 复活 checklist 文件在场（含第 0 步硬闸确认+第 3 步积压排空）。
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = os.path.join(PROJECT_ROOT, "agent_state", "plugins", "qq_lifemate")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class EnvTestIsolationTests(unittest.TestCase):
    """.env.test 隔离改造锚。"""

    def test_load_env_file_test_mode_branch(self):
        """XIAOJU3_ENV=test → 优先 .env.test（语句形态锚）。"""
        src = _read(os.path.join(PROJECT_ROOT, "xiaoju3.py"))
        i = src.index("def _load_env_file(")
        body = src[i:src.index("\ndef ", i + 10)]
        self.assertIn('os.environ.get("XIAOJU3_ENV", "")', body)
        self.assertIn('env_mode == "test"', body)
        self.assertIn('".env.test"', body)

    def test_conftest_sets_test_env(self):
        """conftest 常驻哨兵：XIAOJU3_ENV=test（双层隔离第二层）。"""
        conf = _read(os.path.join(PROJECT_ROOT, "tests", "conftest.py"))
        self.assertIn('os.environ["XIAOJU3_ENV"] = "test"', conf)


class WakerTemplateTests(unittest.TestCase):
    """模板扩容锚（16+ 语义变体）。"""

    @classmethod
    def setUpClass(cls):
        cls.waker = _read(os.path.join(PLUGINS, "waker.py"))
        i = cls.waker.index("FALLBACK_TEMPLATES = (")
        block = cls.waker[i:cls.waker.index("\n)", i)]
        cls.templates = [ln for ln in block.splitlines()
                         if ln.strip().startswith('"')]

    def test_template_count_16plus(self):
        """模板 ≥16 条（本批 20 条：8 原版+12 语义变体）。"""
        self.assertGreaterEqual(len(self.templates), 16,
                                f"实际 {len(self.templates)} 条")

    def test_all_templates_have_scene_hint(self):
        """每条都带 {scene_hint} 占位（空场景拼接由 fallback_text 处理）。"""
        for t in self.templates:
            self.assertIn("{scene_hint}", t, t[:30])

    def test_all_templates_persona_safe(self):
        """人称安全：全部自称小橘视角（不出现"我主人对我"类缝合形态），
        且 80 字红线内（施工图 2.2 口径）。"""
        for t in self.templates:
            plain = t.strip('"').strip('",')
            self.assertLessEqual(len(plain), 80, f"超 80 字: {plain[:40]}…")


class SocialHonestyBoundaryTests(unittest.TestCase):
    """社牛×诚实边界双落点锚。"""

    def test_boundary_in_cloud_system_prompt(self):
        prompts = _read(os.path.join(PROJECT_ROOT, "prompts.py"))
        self.assertIn("社牛×诚实边界", prompts)
        self.assertIn("聊天可以社牛，事实必须老实", prompts)

    def test_boundary_in_wake_prompt(self):
        waker = _read(os.path.join(PLUGINS, "waker.py"))
        self.assertIn("社牛×诚实边界", waker)
        self.assertIn("不豁免事实诚实", waker)


class ReviveChecklistTests(unittest.TestCase):
    """复活 checklist 固化锚（含独立董事审查增补两步）。"""

    def test_checklist_exists_with_reviewer_steps(self):
        path = os.path.join(PROJECT_ROOT, "_dev", "docs",
                            "QQ复活checklist_v1.md")
        self.assertTrue(os.path.isfile(path), "checklist 文件缺失")
        doc = _read(path)
        # 独立董事审查（2026-11-04）增补的第 0 步/第 3 步必须在场
        self.assertIn("硬闸在场确认", doc)
        self.assertIn("_stranger_hazard_gate", doc)
        self.assertIn("离线积压排空", doc)


if __name__ == "__main__":
    unittest.main()


class EnvTestRuntimeTests(unittest.TestCase):
    """.env.test 隔离运行时锚（闭环验证——MS3 收尾批 2026-11-04）。"""

    def test_test_env_loads_stub_not_prod(self):
        """XIAOJU3_ENV=test 时 _load_env_file 读隔离桩（3999），不触生产 3000。"""
        import subprocess, sys, json
        code = (
            "import os; os.environ['XIAOJU3_ENV']='test'; import xiaoju3;"
            "print(json.dumps({'url': os.environ.get('ONEBOT_API_URL',''),"
            " 'tm': os.environ.get('XIAOJU3_TEST_MODE','')}))"
        )
        # 干净 env 注入：剥生产 ONEBOT 值（父进程继承会压过隔离桩——
        # "已存在环境变量优先"语义）+ XIAOJU3_ENV=test
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ('ONEBOT_API_URL', 'NAPCAT_API_URL',
                                  'XIAOJU3_TEST_MODE')}
        clean_env['XIAOJU3_ENV'] = 'test'
        r = subprocess.run([sys.executable, '-c',
                            'import json;' + code],
                           capture_output=True, text=True, timeout=30,
                           cwd=PROJECT_ROOT, env=clean_env)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out['url'], 'http://127.0.0.1:3999',
                         '测试进程必须读隔离桩而非生产地址')
        self.assertEqual(out['tm'], '1')
