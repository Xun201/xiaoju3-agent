# -*- coding: utf-8 -*-
"""history_backup.py 备份链高强度单测（批63，2026-11-10）。

背景：2026-11-09 22:52 生产 history_console.json 被覆写清空且零留底。
本测试锁定备份链的全部语义面：触发条件、清空立即留底、指纹去重、节流、
轮换真删、开关、损坏旧文件、brain/xiaoju3 双通道接线。全部 tmp 文件，
不碰真实 agent_state。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import history_backup


class HistoryBackupCore(unittest.TestCase):
    """核心语义：快照触发/去重/节流/清空/轮换。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "history_console.json")
        self._env_backup = os.environ.get("XIAOJU3_HISTORY_BACKUP")
        os.environ.pop("XIAOJU3_HISTORY_BACKUP", None)   # 缺省=开
        self.addCleanup(self._restore_env)
        self._throttle = history_backup.THROTTLE_SECS
        self.addCleanup(lambda: setattr(history_backup,
                                        "THROTTLE_SECS", self._throttle))

    def _restore_env(self):
        if self._env_backup is None:
            os.environ.pop("XIAOJU3_HISTORY_BACKUP", None)
        else:
            os.environ["XIAOJU3_HISTORY_BACKUP"] = self._env_backup

    def _snaps(self):
        return [p for p in os.listdir(self._tmp.name)
                if ".snap-" in p and p.endswith(".json")]

    def _write_main(self, history):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False)

    def _read_snap_content(self, snap_name):
        with open(os.path.join(self._tmp.name, snap_name),
                  encoding="utf-8") as f:
            return json.load(f)

    # ---------- 触发条件 ----------

    def test_first_save_no_old_file_no_snapshot(self):
        """首存（无旧文件）：零快照零目录副作用。"""
        self.assertIsNone(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "hi"}]))
        self.assertEqual(self._snaps(), [])

    def test_empty_old_content_no_snapshot(self):
        """旧内容为空列表：无信息量不快照。"""
        self._write_main([])
        self.assertIsNone(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "hi"}]))
        self.assertEqual(self._snaps(), [])

    def test_nonexistent_dir_no_crash(self):
        """路径目录不存在：返回 None 不抛（save_memory 会 makedirs）。"""
        p = os.path.join(self._tmp.name, "no_such_dir", "h.json")
        self.assertIsNone(history_backup.snapshot_before_save(p, []))

    def test_corrupt_old_file_silent_none(self):
        """旧文件损坏（非法 JSON）：静默 None，不抛、不快照、不挡落盘。"""
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken json!!")
        self.assertIsNone(history_backup.snapshot_before_save(self.path, []))
        self.assertEqual(self._snaps(), [])

    def test_old_not_a_list_no_snapshot(self):
        """旧内容合法 JSON 但非列表（dict）：按无从备份处理。"""
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"not": "a list"}, f)
        self.assertIsNone(history_backup.snapshot_before_save(self.path, []))

    # ---------- 常规快照 ----------

    def test_overwrite_snapshots_nonempty_old(self):
        """常规覆写：旧非空内容被完整快照，内容逐字一致。"""
        old = [{"role": "user", "content": "第一条"},
               {"role": "assistant", "content": "第二条", "source": "🏠 本地"}]
        self._write_main(old)
        snap = history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "新"}])
        self.assertTrue(snap and os.path.isfile(snap))
        snaps = self._snaps()
        self.assertEqual(len(snaps), 1)
        self.assertEqual(self._read_snap_content(snaps[0]), old)

    def test_snapshot_keeps_think_and_source_fields(self):
        """快照保留 think/source 等全部字段（恢复=完整历史，不削字段）。"""
        old = [{"role": "assistant", "content": "正文", "think": "思考过程",
                "source": "🧠 云端", "think_secs": 1.2, "ts": "2026-11-10"}]
        self._write_main(old)
        history_backup.snapshot_before_save(self.path, [])
        snaps = self._snaps()
        self.assertEqual(self._read_snap_content(snaps[0]), old)

    # ---------- 清空立即留底 ----------

    def test_clearing_always_snapshots(self):
        """清空（新内容=[]）：绕过指纹与节流，必产生快照——事故同款场景。"""
        old = [{"role": "user", "content": "要被清空的内容"}]
        self._write_main(old)
        p1 = history_backup.snapshot_before_save(self.path, [])
        self.assertTrue(p1)
        self._write_main([])   # 主落盘真清空（save_memory 后半段）
        # 再清空：旧内容已是空列表 → 无信息量不快照（幂等）
        p2 = history_backup.snapshot_before_save(self.path, [])
        self.assertIsNone(p2)
        self.assertEqual(len(self._snaps()), 1)

    def test_clearing_bypasses_throttle(self):
        """节流窗口内的清空仍立即留底（throttle=9999 也拦不住）。"""
        history_backup.THROTTLE_SECS = 9999
        self._write_main([{"role": "user", "content": "x"}])
        self.assertTrue(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "y"}]))
        self.assertTrue(history_backup.snapshot_before_save(self.path, []))
        self.assertEqual(len(self._snaps()), 2)

    # ---------- 指纹去重与节流 ----------

    def test_dedup_same_fingerprint_skips(self):
        """内容与最近快照同指纹：不重复落盘（节流关闭隔离验证）。"""
        history_backup.THROTTLE_SECS = 0
        old = [{"role": "user", "content": "same"}]
        self._write_main(old)
        self.assertTrue(history_backup.snapshot_before_save(self.path, old))
        self.assertIsNone(history_backup.snapshot_before_save(self.path, old))
        self.assertEqual(len(self._snaps()), 1)

    def test_dedup_key_order_insensitive(self):
        """指纹键序无关：同内容不同键序视为相同，不重复快照。"""
        history_backup.THROTTLE_SECS = 0
        self._write_main([{"role": "user", "content": "a", "ts": "t1"}])
        self.assertTrue(history_backup.snapshot_before_save(self.path, []))
        # 键序翻转的"相同内容"
        self._write_main([{"ts": "t1", "content": "a", "role": "user"}])
        self.assertIsNone(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "b"}]))
        self.assertEqual(len(self._snaps()), 1)

    def test_throttle_blocks_rapid_normal_saves(self):
        """节流窗口内的常规覆写跳过（滚动高频写不逐笔快照）。"""
        self._write_main([{"role": "user", "content": "v1"}])
        self.assertTrue(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "v2"}]))
        self._write_main([{"role": "user", "content": "v2"}])
        self.assertIsNone(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "v3"}]))
        self.assertEqual(len(self._snaps()), 1)

    def test_corrupt_latest_snapshot_still_snapshots(self):
        """最近快照读坏：按"需要新快照"处理，不因快照损坏漏备。"""
        history_backup.THROTTLE_SECS = 0
        self._write_main([{"role": "user", "content": "v1"}])
        first = history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "v2"}])
        with open(first, "w", encoding="utf-8") as f:
            f.write("garbage")
        self._write_main([{"role": "user", "content": "v2"}])
        self.assertTrue(history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "v3"}]))

    # ---------- 轮换与真删 ----------

    def test_rotation_keeps_latest_only(self):
        """轮换：超出 KEEP 的最旧快照真删（不存在=删干净，不进回收站）。"""
        self._write_main([{"role": "user", "content": "x"}])
        keep = 3
        for i in range(6):
            # 生产同序：先写新快照再轮换（snapshot_before_save 内部顺序）
            history_backup._write_snapshot(
                self.path, [{"role": "user", "content": "x"}],
                history_backup._ts_tag())
            history_backup._rotate_for(self.path, keep=keep)
        snaps = history_backup._sorted_snaps(self.path)
        self.assertEqual(len(snaps), keep)

    def test_rotation_uses_hard_delete_channel(self):
        """轮换删除走 hard_delete 原生通道（回收站红线：禁裸 os.remove）。"""
        self._write_main([{"role": "user", "content": "x"}])
        calls = []

        def fake_hard_remove(p):
            calls.append(p)
            os.remove(p)   # 假通道也真删文件，轮换数学可验证
            return True

        fake_mod = mock.MagicMock(hard_remove=fake_hard_remove)
        with mock.patch.dict(sys.modules, {"hard_delete": fake_mod}):
            for _ in range(5):
                history_backup._write_snapshot(
                    self.path, [{"role": "user", "content": "x"}],
                    history_backup._ts_tag())
                history_backup._rotate_for(self.path, keep=2)
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(len(history_backup._sorted_snaps(self.path)), 2)

    # ---------- 开关 ----------

    def test_disabled_by_env(self):
        """XIAOJU3_HISTORY_BACKUP=0：全链关闭零动作。"""
        os.environ["XIAOJU3_HISTORY_BACKUP"] = "0"
        self._write_main([{"role": "user", "content": "x"}])
        self.assertIsNone(history_backup.snapshot_before_save(self.path, []))
        self.assertEqual(self._snaps(), [])
        for v in ("false", "off"):
            os.environ["XIAOJU3_HISTORY_BACKUP"] = v
            self.assertIsNone(history_backup.snapshot_before_save(self.path, []))

    def test_never_raises_garbage_input(self):
        """任何畸形输入都不外抛（备份绝不挡落盘）：filepath 各种坏形态。"""
        for bad in (None, "", 123, os.path.join(self._tmp.name, "no", "x.json")):
            try:
                history_backup.snapshot_before_save(bad, [])
            except Exception as e:   # noqa: BLE001
                self.fail("snapshot_before_save(%r) 抛异常: %s" % (bad, e))

    def test_relative_filepath_uses_abspath_dir(self):
        """相对路径 filepath：快照落到 abspath 目录，不炸不散落 cwd。

        自管 cwd（全量套件有历史 chdir 泄漏先例——不依赖外部 cwd 状态）。"""
        anchor = os.getcwd()
        self.addCleanup(lambda: os.path.exists(anchor) and os.chdir(anchor))
        os.chdir(self._tmp.name)
        rel = "relative_history_test.json"
        with open(rel, "w", encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "相对路径"}], f)
        snap = history_backup.snapshot_before_save(rel, [])
        self.assertTrue(snap and os.path.isabs(snap))
        self.assertTrue(os.path.isfile(snap))
        self.assertEqual(os.path.dirname(snap),
                         os.path.abspath(self._tmp.name))

    def test_unicode_and_large_history_snapshot_roundtrip(self):
        """大体积中文/Emoji/嵌套结构历史：快照逐字往返无损。"""
        old = [{"role": "user", "content": "中文🌟" * 500},
               {"role": "assistant", "content": "回复", "think": "思考" * 800},
               {"role": "assistant", "content": "表", "tables": [["1", "2"]] * 50}]
        self._write_main(old)
        snap = history_backup.snapshot_before_save(
            self.path, [{"role": "user", "content": "新"}])
        self.assertTrue(snap)
        snaps = self._snaps()
        self.assertEqual(len(snaps), 1)
        self.assertEqual(self._read_snap_content(snaps[0]), old)


class HistoryBackupWiring(unittest.TestCase):
    """双通道接线：brain.save_memory / xiaoju3.save_memory 覆写前真快照。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._env_backup = os.environ.get("XIAOJU3_HISTORY_BACKUP")
        os.environ.pop("XIAOJU3_HISTORY_BACKUP", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._env_backup is None:
            os.environ.pop("XIAOJU3_HISTORY_BACKUP", None)
        else:
            os.environ["XIAOJU3_HISTORY_BACKUP"] = self._env_backup

    def _snaps_for(self, main_path):
        d = os.path.dirname(main_path)
        return [p for p in os.listdir(d)
                if p.startswith(os.path.basename(main_path) + ".snap-")
                and p.endswith(".json")]

    def test_brain_save_memory_wires_backup(self):
        """brain.save_memory：第二次落盘前旧内容自动进快照。"""
        import brain
        path = os.path.join(self._tmp.name, "history_console.json")
        brain.save_memory([{"role": "user", "content": "第一轮"}], path)
        self.assertEqual(self._snaps_for(path), [])   # 首存无快照
        brain.save_memory([{"role": "user", "content": "第二轮"}], path)
        snaps = self._snaps_for(path)
        self.assertEqual(len(snaps), 1)
        with open(os.path.join(self._tmp.name, snaps[0]),
                  encoding="utf-8") as f:
            snap_content = json.load(f)
        self.assertEqual(
            snap_content, [{"role": "user", "content": "第一轮"}])

    def test_brain_clear_wires_backup(self):
        """brain.save_memory([], path)：清空立即留底（事故通道实锚）。"""
        import brain
        path = os.path.join(self._tmp.name, "history_web.json")
        brain.save_memory([{"role": "user", "content": "别丢"}], path)
        brain.save_memory([], path)   # /clear 同款调用
        snaps = self._snaps_for(path)
        self.assertEqual(len(snaps), 1)
        with open(os.path.join(self._tmp.name, snaps[0]),
                  encoding="utf-8") as f:
            self.assertEqual(json.load(f),
                             [{"role": "user", "content": "别丢"}])

    def test_xiaoju_cli_save_wires_backup(self):
        """xiaoju3.save_memory（终端通道）：覆写前旧历史进快照。"""
        import xiaoju3
        old_file = xiaoju3.CLI_MEMORY_FILE
        path = os.path.join(self._tmp.name, "history_terminal.json")
        xiaoju3.CLI_MEMORY_FILE = path
        self.addCleanup(lambda: setattr(xiaoju3, "CLI_MEMORY_FILE", old_file))
        xiaoju3.save_memory([{"role": "system", "content": "S"},
                             {"role": "user", "content": "终端一轮"}])
        self.assertEqual(self._snaps_for(path), [])
        xiaoju3.save_memory([{"role": "system", "content": "S"},
                             {"role": "user", "content": "终端二轮"}])
        snaps = self._snaps_for(path)
        self.assertEqual(len(snaps), 1)
        with open(os.path.join(self._tmp.name, snaps[0]),
                  encoding="utf-8") as f:
            self.assertEqual(json.load(f),
                             [{"role": "user", "content": "终端一轮"}])

    def test_backup_failure_never_blocks_save(self):
        """备份链内部炸掉：主落盘照常完成（保险丝语义）。"""
        import brain
        path = os.path.join(self._tmp.name, "history_console.json")
        brain.save_memory([{"role": "user", "content": "旧"}], path)
        with mock.patch.object(history_backup, "snapshot_before_save",
                               side_effect=RuntimeError("boom")):
            try:
                brain.save_memory([{"role": "user", "content": "新"}], path)
            except Exception as e:   # noqa: BLE001
                self.fail("备份失败阻断落盘: %s" % e)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f),
                             [{"role": "user", "content": "新"}])


if __name__ == "__main__":
    unittest.main()
