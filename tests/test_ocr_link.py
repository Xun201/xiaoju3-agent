# -*- coding: utf-8 -*-
"""OCR 截图意图链接线回归锚（2026-11-04 主线收官批）。

链路：截图就绪 → _vision_reply_for → 本地 OCR 优先（文本意图直答/
视觉问题带 OCR 上下文）→ 云端 GLM-4V 兜底。
锚：
  1) 接线在场（本地 OCR 优先链语句锚）；
  2) 文本意图正则命中面（什么字/读一下/验证码…）；
  3) vision_ask_image 兼容 extra_context（旧签名调用不炸）；
  4) 端到端：真图（含文字）+ 文本意图问题 → 回答含图中文字+本地 OCR 标注。
"""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class OcrLinkWiringTests(unittest.TestCase):
    """接线锚（语句形态）。"""

    def test_dashboard_ocr_first_chain(self):
        src = _read("xiaoju3_dashboard.py")
        i = src.index("def _vision_reply_for(")
        body = src[i:src.index("\n@app.route", i)]
        self.assertIn("import ocr_local", body)
        self.assertIn("ocr_available()", body)
        self.assertIn("extract_text(shot_path)", body)
        # 本地直答必须在云端兜底之前
        self.assertLess(body.index("ocr_local"), body.index("vision_ask_image"))

    def test_text_intent_regex(self):
        src = _read("xiaoju3_dashboard.py")
        self.assertIn("什么字|写了|写的|读一?下", src)
        self.assertIn("验证码", src)

    def test_vision_extra_context_compat(self):
        """vision_ask_image 增参向后兼容（旧两参调用不炸）。"""
        import inspect
        import vision_tools
        sig = inspect.signature(vision_tools.vision_ask_image)
        self.assertIn("extra_context", sig.parameters)
        self.assertEqual(sig.parameters["extra_context"].default, "")


class OcrLinkE2eTests(unittest.TestCase):
    """端到端（本地 OCR 在线时跑，缺席 skip）。"""

    def test_e2e_text_question_local_answer(self):
        import ocr_local
        if not ocr_local.ocr_available():
            self.skipTest("本地 OCR 模型不在线")
        # 造一张含文字的图（复用三类样图 B 形态）
        import tempfile
        from PIL import Image, ImageDraw
        tmp = os.path.join(tempfile.mkdtemp(), "e2e.png")
        img = Image.new("RGB", (520, 200), "white")
        d = ImageDraw.Draw(img)
        d.text((20, 20), "Invoice Total 998 Yuan", fill="black")
        d.text((20, 70), "Order XJ3-2026-1104", fill="black")
        img.save(tmp)

        from xiaoju3_dashboard import _vision_reply_for
        reply = _vision_reply_for(tmp, "图里写的什么字？")
        self.assertIn("998", reply, f"回答应含图中文字: {reply[:120]}")
        self.assertIn("本地 OCR", reply)


if __name__ == "__main__":
    unittest.main()
