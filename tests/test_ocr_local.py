# -*- coding: utf-8 -*-
"""OCR 模块单元测试（mock 模块内 urlopen——正确 patch 层级）。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_dev"))

import ocr_local


class OcrAvailabilityTests(unittest.TestCase):
    def test_ollama_down(self):
        with mock.patch.object(ocr_local.urllib.request, "urlopen",
                               side_effect=ConnectionRefusedError):
            self.assertFalse(ocr_local.ocr_available())

    def test_ollama_up_no_model(self):
        import json as _j
        resp = mock.MagicMock()
        resp.read.return_value = _j.dumps({"models": [{"name": "other"}]}).encode()
        with mock.patch.object(ocr_local.urllib.request, "urlopen",
                               return_value=resp):
            self.assertFalse(ocr_local.ocr_available())

    def test_ollama_up_model_present(self):
        import json as _j
        resp = mock.MagicMock()
        resp.read.return_value = _j.dumps({"models": [{"name": "richardyoung/xiaomi-ocr-0:latest"}]}).encode()
        with mock.patch.object(ocr_local.urllib.request, "urlopen",
                               return_value=resp):
            self.assertTrue(ocr_local.ocr_available())


class OcrExtractTests(unittest.TestCase):
    def _make_resp(self, content):
        import json as _j
        resp = mock.MagicMock()
        resp.read.return_value = _j.dumps({"message": {"content": content}}).encode()
        return resp

    def test_extract_success(self):
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")), \
                mock.patch.object(ocr_local.urllib.request, "urlopen",
                                  return_value=self._make_resp("提取的文字")):
            result = ocr_local.extract_text("test.png")
        self.assertEqual(result, "提取的文字")

    def test_extract_empty_returns_none(self):
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")), \
                mock.patch.object(ocr_local.urllib.request, "urlopen",
                                  return_value=self._make_resp("  ")):
            result = ocr_local.extract_text("test.png")
        self.assertIsNone(result)

    def test_extract_timeout_returns_none(self):
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")), \
                mock.patch.object(ocr_local.urllib.request, "urlopen",
                                  side_effect=TimeoutError):
            result = ocr_local.extract_text("test.png")
        self.assertIsNone(result)

    def test_file_not_found_returns_none(self):
        result = ocr_local.extract_text("nonexistent.png")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
