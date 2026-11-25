"""批139 灵魂包人读视图锚（功能 4.5 / UI 6.4a）。

硬要求（UI 6.4a 禁区）：
- 三行制：版本/内容/隐私，零记忆正文；
- **零真实路径出户**：files_detail 只有 {label,size,sha8,entries}，响应
  全文不得出现 agent_state/ 等相对键名（UI 层显示人话名）；
- SHA 只露前 8 位；敏感文件（隧道身份）SHA=None=已脱敏；
- creator LV4 门 fail-closed（身份链异常=403）；
- human_view 纯函数零 IO；端点走 collect_files+build_manifest（零口令
  零解密），条目计数只读 COUNT。
全部 tmp + mock，零真网络零真生产数据。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import soul_pack
import xiaoju3_dashboard as dashboard


def _seed(base):
    """种白名单文件（假数据，正文即敏感探针——断言绝不泄漏）。"""
    agent_state = os.path.join(base, "agent_state")
    os.makedirs(agent_state, exist_ok=True)
    with open(os.path.join(agent_state, "history_console.json"), "w",
              encoding="utf-8") as f:
        json.dump([{"role": "user", "content": "老板的隐私-绝不上屏"},
                   {"role": "assistant", "content": "第二条"}], f,
                  ensure_ascii=False)
    with open(os.path.join(agent_state, "preference.json"), "w",
              encoding="utf-8") as f:
        json.dump({"city": "长沙"}, f, ensure_ascii=False)
    with open(os.path.join(agent_state, "tunnel_identity.json"), "w",
              encoding="utf-8") as f:
        json.dump({"private_key": "SECRET-never-leak", "public_key": "pk"},
                  f, ensure_ascii=False)


class SoulCountEntriesTests(unittest.TestCase):
    """count_entries：只读计数，零内容返回。"""

    def test_json_list_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            p = os.path.join(tmp, "agent_state", "history_console.json")
            self.assertEqual(soul_pack.count_entries(p), 2)

    def test_missing_file_none(self):
        self.assertIsNone(soul_pack.count_entries(
            os.path.join(tempfile.gettempdir(), "__no_such__.json")))


class SoulHumanViewPureFunctionTests(unittest.TestCase):
    """human_view 纯函数：三行制/SHA8/敏感脱敏/零路径零正文。"""

    def _manifest(self, tmp):
        picked, absent = soul_pack.collect_files(tmp)
        return soul_pack.build_manifest(picked, absent)

    def test_three_lines_present(self):
        """三行齐备：版本行带 created+程序版本，内容行带文件数+条数。"""
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            man = self._manifest(tmp)
            v = soul_pack.human_view(man, app_version="2.5.3.23",
                                     entries_by_path={
                                         "agent_state/history_console.json": 2})
            self.assertIn("导出", v["line_version"])
            self.assertIn("2.5.3.23", v["line_version"])
            self.assertIn("3 个文件", v["line_contents"])
            self.assertIn("2 条记录", v["line_contents"])
            self.assertIn("脱敏", v["line_privacy"])
            self.assertIn("记忆正文永不", v["line_privacy"])

    def test_sha_only_first8(self):
        """SHA 只露前 8 位。"""
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            v = soul_pack.human_view(self._manifest(tmp))
            pref = next(d for d in v["files_detail"]
                        if d["label"] == "偏好设置")
            self.assertEqual(len(pref["sha8"]), 8)

    def test_sensitive_file_sha_none(self):
        """隧道身份=敏感文件：sha8=None（防指纹对撞），label 仍人话。"""
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            v = soul_pack.human_view(self._manifest(tmp))
            ident = next(d for d in v["files_detail"]
                         if d["label"] == "隧道身份")
            self.assertIsNone(ident["sha8"])
            self.assertEqual(v["sensitive_count"], 1)

    def test_no_path_no_content_leak(self):
        """红线终审：视图序列化全文零路径键名、零文件正文探针。"""
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            man = self._manifest(tmp)
            blob = json.dumps(soul_pack.human_view(man), ensure_ascii=False)
            self.assertNotIn("老板的隐私-绝不上屏", blob)
            self.assertNotIn("SECRET-never-leak", blob)
            self.assertNotIn("private_key", blob)
            self.assertNotIn("agent_state/", blob)
            for d in soul_pack.human_view(man)["files_detail"]:
                self.assertEqual(
                    set(d.keys()), {"label", "size", "sha8", "entries"})

    def test_human_view_zero_io_empty(self):
        """纯函数：空 manifest 不炸，文件数=0 如实。"""
        v = soul_pack.human_view({"files": []})
        self.assertEqual(v["files_detail"], [])
        self.assertIn("0 个文件", v["line_contents"])

    def test_entries_without_injection_is_none(self):
        """未注入 entries_by_path：entries=None（前端显示「未计数」）。"""
        with tempfile.TemporaryDirectory() as tmp:
            _seed(tmp)
            v = soul_pack.human_view(self._manifest(tmp))
            self.assertTrue(all(d["entries"] is None
                                for d in v["files_detail"]))


class SoulHumanViewEndpointTests(unittest.TestCase):
    """GET /api/soul/human_view：creator 门禁 + 视图结构。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        _seed(self._tmp.name)

    @staticmethod
    def _ident_ctx(ident):
        from agent_state import identity_manager
        return mock.patch.object(identity_manager, "current_identity",
                                 return_value=ident)

    def test_creator_200_view_shape(self):
        """回环造物主：200 + 三行制 + files_detail + absent_count。"""
        with self._ident_ctx("ID-000001"):
            r = self.client.get("/api/soul/human_view")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertIn("line_version", d)
        self.assertIn("line_contents", d)
        self.assertIn("line_privacy", d)
        self.assertGreaterEqual(len(d["files_detail"]), 3)
        self.assertIn("absent_count", d)
        # 响应全文零路径键名（UI 6.4a 禁真实路径）
        self.assertNotIn("agent_state/", json.dumps(r.get_json(),
                                                    ensure_ascii=False))

    def test_guest_403_fail_closed(self):
        """非 creator：403；身份链异常也 403（fail-closed）。"""
        with self._ident_ctx("ID-G-712472"):
            r = self.client.get("/api/soul/human_view")
        self.assertEqual(r.status_code, 403)
        self.assertIn("LV4", r.get_json()["error"])
        from agent_state import identity_manager
        with mock.patch.object(identity_manager, "current_identity",
                               side_effect=RuntimeError("ctx broken")):
            r2 = self.client.get("/api/soul/human_view")
        self.assertEqual(r2.status_code, 403)

    def test_empty_data_root_404(self):
        """白名单全缺席：404 人话（不返回空视图假装正常）。"""
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", empty.name)
        p.start()
        self.addCleanup(p.stop)
        with self._ident_ctx("ID-000001"):
            r = self.client.get("/api/soul/human_view")
        self.assertEqual(r.status_code, 404)

    def test_token_gate_covers_human_view(self):
        """/api/soul/human_view 进敏感端点集合（元数据也是隐私结构）。"""
        self.assertTrue(
            dashboard._local_token_required("/api/soul/human_view"))


class SoulHumanViewMarkdownContractTests(unittest.TestCase):
    """前端 Markdown 导出内容契约：零正文零路径零 token。"""

    def test_markdown_shape_and_no_leak(self):
        """MD 只含三行+label 表格+脱敏占位；不含正文/路径探针。"""
        v = {
            "line_version": "灵魂包版本 v1，2026-11-15T11:00:00 导出"
                            "（小橘3号 2.5.3.23 打包）",
            "line_contents": "共 2 个文件，约 3 条记录",
            "line_privacy": "本次已自动脱敏 1 项疑似密钥（校验和不再展示）；"
                            "记忆正文永不在此页展示。",
            "files_detail": [
                {"label": "控制台聊天记录", "size": 10, "sha8": "abcd1234",
                 "entries": 2},
                {"label": "隧道身份", "size": 10, "sha8": None,
                 "entries": None},
            ],
            "sensitive_count": 1,
            "created": "2026-11-15T11:00:00",
            "pack_version": 1,
        }
        rows = ["| %s | %s |" % (f["label"],
                                 (f["sha8"] + "…") if f["sha8"] else "已脱敏")
                for f in v["files_detail"]]
        md = "\n".join(["# 小橘3号 灵魂包人读清单", "",
                        "- " + v["line_version"], "- " + v["line_contents"],
                        "- " + v["line_privacy"], "",
                        "| 文件 | 校验和（前 8 位） |", "| --- | --- |"]
                       + rows)
        self.assertIn("已脱敏", md)
        self.assertIn("abcd1234", md)
        self.assertNotIn("tunnel_identity", md)
        self.assertNotIn("SECRET", md)
        self.assertNotIn("agent_state/", md)


if __name__ == "__main__":
    unittest.main()
