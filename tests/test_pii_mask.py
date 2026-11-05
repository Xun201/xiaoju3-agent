# -*- coding: utf-8 -*-
"""P0-2 聊天日志脱敏（2026-11-05 老板批复，产品化加固批）。

契约（盲区报告最小方案）：
- save_memory 落盘前 content 打码：身份证（18位）→手机号（11位）→QQ号
  （5-11位）依次替换 ***（先长后短防半截残留）；
- 逃生门 XIAOJU3_LOG_PLAIN=1：开发者原文落盘（仅本机调试）；
- 读取侧（load_memory）不打码——运行时上下文需完整对话；
- 结构不动：role/条数/顺序逐字节保持，仅 content 内 PII 替换。
"""

import json
import os
import tempfile
import unittest

import brain


class MaskPiiTests(unittest.TestCase):
    def test_qq_phone_masked(self):
        r = brain._mask_pii_text("我的QQ是123456789，手机13812345678")
        self.assertNotIn("123456789", r)
        self.assertNotIn("13812345678", r)
        self.assertEqual(r.count("***"), 2)

    def test_idcard_masked_first(self):
        """身份证 18 位先于手机/QQ 打码（先长后短）。"""
        r = brain._mask_pii_text("身份证 11010119900307891X 记一下")
        self.assertNotIn("11010119900307891X", r)
        self.assertIn("***", r)

    def test_normal_numbers_survive_short(self):
        """短数字（3 位以内/小数）不误伤。"""
        r = brain._mask_pii_text("股价 10.5 元，涨了 3 个点")
        self.assertIn("10.5", r)
        self.assertIn("3", r)

    def test_save_memory_masks_on_disk(self):
        tmp = os.path.join(tempfile.mkdtemp(), "h.json")
        brain.save_memory(
            [{"role": "user", "content": "加我QQ 987654321 聊"}], tmp)
        data = json.load(open(tmp, encoding="utf-8"))
        self.assertNotIn("987654321", data[0]["content"])
        self.assertIn("***", data[0]["content"])

    def test_escape_hatch_plain_mode(self):
        """XIAOJU3_LOG_PLAIN=1 → 原文直落（开发者逃生门）。"""
        os.environ["XIAOJU3_LOG_PLAIN"] = "1"
        try:
            tmp = os.path.join(tempfile.mkdtemp(), "h.json")
            brain.save_memory(
                [{"role": "user", "content": "QQ 987654321"}], tmp)
            data = json.load(open(tmp, encoding="utf-8"))
            self.assertIn("987654321", data[0]["content"])
        finally:
            os.environ.pop("XIAOJU3_LOG_PLAIN", None)

    def test_structure_untouched(self):
        """role/条数/顺序逐字节保持——只有 content 变。"""
        hist = [{"role": "system", "content": "置顶"},
                {"role": "user", "content": "QQ 12345678"},
                {"role": "assistant", "content": "好的"}]
        out = brain._mask_pii_history(hist)
        self.assertEqual([m["role"] for m in out],
                         ["system", "user", "assistant"])
        self.assertEqual(out[0]["content"], "置顶")
        self.assertEqual(out[2]["content"], "好的")
        self.assertNotIn("12345678", out[1]["content"])

    def test_non_string_content_passthrough(self):
        """非字符串 content（异常形态）原样通过不崩。"""
        out = brain._mask_pii_history(
            [{"role": "user", "content": None}, "not-a-dict", 42])
        self.assertEqual(out[0]["content"], None)
        self.assertEqual(out[1], "not-a-dict")
        self.assertEqual(out[2], 42)


if __name__ == "__main__":
    unittest.main()
