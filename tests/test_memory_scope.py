"""记忆库白名单闸（agent_state/memory_scope.py）离线测试。

覆盖：
- 默认只放行 xiaoju3-project；
- 名单外的库/空库名一律拒绝（fail-closed），异常文案是人话；
- 配置文件生效（AGENT_STATE_DIR 下的 memory_scope.json）；
- 配置坏（非法 JSON / 空列表 / 非字符串元素）→ 回落内置默认，绝不放开全部；
- 环境变量 XIAOJU3_MEMORY_BANKS 优先级最高；
- 审计事件落 agent_events.jsonl，开关 =0 时不写；
- 灌库脚本 hindsight_batch_import 的目标库来自白名单，名单外库 run() 不写库。
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent_state import memory_scope as ms


class MemoryScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_scope_test_")
        self._env = {k: os.environ.get(k) for k in
                     ("AGENT_STATE_DIR", ms.ENV_BANKS, ms.ENV_AUDIT)}
        os.environ["AGENT_STATE_DIR"] = self.tmp
        os.environ.pop(ms.ENV_BANKS, None)
        os.environ[ms.ENV_AUDIT] = "0"

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_scope(self, payload):
        p = os.path.join(self.tmp, ms.SCOPE_FILE_NAME)
        with open(p, "w", encoding="utf-8") as fh:
            if isinstance(payload, str):
                fh.write(payload)
            else:
                json.dump(payload, fh, ensure_ascii=False)

    # ---- 默认口径 ----
    def test_default_only_allows_project_bank(self):
        self.assertEqual(list(ms.allowed_banks()), ["xiaoju3-project"])
        self.assertTrue(ms.is_allowed("xiaoju3-project"))
        self.assertFalse(ms.is_allowed("someone-else"))
        self.assertEqual(ms.primary_bank(), "xiaoju3-project")

    def test_other_bank_is_refused_with_human_message(self):
        with self.assertRaises(ms.MemoryScopeRefused) as ctx:
            ms.require_bank("other-bank")
        msg = str(ctx.exception)
        self.assertIn("other-bank", msg)
        self.assertIn("xiaoju3-project", msg)
        self.assertIn("memory_scope.json", msg)

    def test_empty_bank_is_refused(self):
        for bad in ("", None, "   ", 123):
            self.assertFalse(ms.is_allowed(bad), bad)
            with self.assertRaises(ms.MemoryScopeRefused):
                ms.require_bank(bad)

    def test_allowed_bank_passes_through(self):
        self.assertEqual(ms.require_bank("xiaoju3-project"),
                         "xiaoju3-project")

    # ---- 配置文件 ----
    def test_config_file_expands_allowlist(self):
        self._write_scope({"banks": ["xiaoju3-project", "xiaoju3-ds-decision"]})
        self.assertTrue(ms.is_allowed("xiaoju3-ds-decision"))
        self.assertEqual(ms.primary_bank(), "xiaoju3-project")

    def test_bad_json_falls_back_to_default(self):
        self._write_scope("{not json")
        self.assertEqual(list(ms.allowed_banks()), ["xiaoju3-project"])
        self.assertFalse(ms.is_allowed("anything"))

    def test_empty_or_bad_entries_fall_back_to_default(self):
        for payload in ({"banks": []}, {"banks": None}, {"banks": [1, "  "]},
                        {"nope": ["x"]}, []):
            self._write_scope(payload)
            self.assertEqual(list(ms.allowed_banks()), ["xiaoju3-project"],
                             payload)

    def test_env_overrides_file(self):
        self._write_scope({"banks": ["from-file"]})
        os.environ[ms.ENV_BANKS] = " bank-a , bank-b ,, "
        self.assertEqual(list(ms.allowed_banks()), ["bank-a", "bank-b"])
        self.assertFalse(ms.is_allowed("from-file"))

    def test_env_all_blank_falls_back(self):
        os.environ[ms.ENV_BANKS] = " , , "
        self.assertEqual(list(ms.allowed_banks()), ["xiaoju3-project"])

    # ---- 审计 ----
    def test_refusal_is_audited(self):
        os.environ[ms.ENV_AUDIT] = "1"
        with self.assertRaises(ms.MemoryScopeRefused):
            ms.require_bank("other-bank")
        path = os.path.join(self.tmp, "agent_events.jsonl")
        self.assertTrue(os.path.isfile(path))
        rec = json.loads(open(path, encoding="utf-8").read().strip().splitlines()[-1])
        self.assertEqual(rec["action"], "memory_scope_refused")
        self.assertEqual(rec["target"], "other-bank")
        self.assertEqual(rec["result"], "refused")

    def test_audit_off_writes_nothing(self):
        os.environ[ms.ENV_AUDIT] = "0"
        with self.assertRaises(ms.MemoryScopeRefused):
            ms.require_bank("other-bank")
        self.assertFalse(os.path.exists(os.path.join(self.tmp,
                                                     "agent_events.jsonl")))

    def test_describe_shape(self):
        d = ms.describe()
        self.assertEqual(d["allowed_banks"], ["xiaoju3-project"])
        self.assertTrue(d["config_file"].endswith(ms.SCOPE_FILE_NAME))


class BatchImportScopeTests(unittest.TestCase):
    """灌库脚本必须只往白名单里的库写。"""

    def setUp(self):
        self._env = {k: os.environ.get(k) for k in
                     ("AGENT_STATE_DIR", ms.ENV_BANKS, ms.ENV_AUDIT,
                      "XIAOJU3_MEMORY_BUFFER")}
        os.environ.pop(ms.ENV_BANKS, None)
        os.environ[ms.ENV_AUDIT] = "0"

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_bank_id_comes_from_allowlist(self):
        os.environ[ms.ENV_BANKS] = "bank-first,bank-second"
        import hindsight_batch_import as hbi
        mod = importlib.reload(hbi)
        self.assertEqual(mod.BANK_ID, "bank-first")
        os.environ.pop(ms.ENV_BANKS, None)
        importlib.reload(hbi)   # 复原，免影响其它用例
        self.assertEqual(hbi.BANK_ID, "xiaoju3-project")

    def test_run_refuses_bank_outside_allowlist(self):
        import hindsight_batch_import as hbi
        old = hbi.BANK_ID
        hbi.BANK_ID = "not-in-allowlist"
        try:
            res = hbi.run(dry_run=True, verbose=False)
        finally:
            hbi.BANK_ID = old
        self.assertFalse(res["ok"])
        self.assertIn("not-in-allowlist", res["error"])
        self.assertIn("未写库", res["note"])


if __name__ == "__main__":
    unittest.main()
