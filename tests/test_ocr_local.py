# -*- coding: utf-8 -*-
"""OCR 模块单元测试（标准 mock 写法：@mock.patch("urllib.request.urlopen")）。

遵守队长指令：①不在测试里用 mock.patch.object(ocr_local.urllib.request,...)
②顶部装饰器 @mock.patch("urllib.request.urlopen") ③mock_resp 配置
__enter__.return_value = mock_resp 支持 with 语句。
"""
import json
import os
import sys
import unittest
from unittest import mock

# M2.11.11 P0 事故锁：conftest 全局设 TEST_MODE=1——测试物理断发
# 但本测试需要 mock urlopen 返回（不是真发）——TEST_MODE 不影响 urlopen mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_dev"))

import ocr_local

# 测试全程禁用网络（防止真发请求）
os.environ["OLLAMA_URL"] = "http://127.0.0.1:11434"


def _make_urlopen_mock(content_bytes=None, models_json=None):
    """构造标准 urlopen mock（支持 with 语句+read() 返回字节）。"""
    mock_resp = mock.MagicMock()
    if content_bytes:
        mock_resp.read.return_value = content_bytes
    if models_json:
        mock_resp.read.return_value = models_json.encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    return mock_resp


class OcrAvailabilityTests(unittest.TestCase):
    """可用性探测（服务挂/模型缺失/正常）——标准装饰器写法。"""

    @mock.patch("urllib.request.urlopen")
    def test_ollama_down(self, mock_urlopen):
        mock_urlopen.side_effect = ConnectionRefusedError
        self.assertFalse(ocr_local.ocr_available())

    @mock.patch("urllib.request.urlopen")
    def test_ollama_up_no_model(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            models_json='{"models": [{"name": "other:model"}]}')
        mock_urlopen.return_value = mock_resp
        self.assertFalse(ocr_local.ocr_available())

    @mock.patch("urllib.request.urlopen")
    def test_ollama_up_model_present(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            models_json='{"models": [{"name": "richardyoung/xiaomi-ocr-0:latest"}]}')
        mock_urlopen.return_value = mock_resp
        self.assertTrue(ocr_local.ocr_available())


class OcrExtractTests(unittest.TestCase):
    """文字提取（正常/空结果/超时/文件不存在）。"""

    @mock.patch("urllib.request.urlopen")
    def test_extract_success(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            content_bytes=json.dumps(
                {"message": {"content": "提取的文字"}}).encode("utf-8"))
        mock_urlopen.return_value = mock_resp
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")):
            result = ocr_local.extract_text("test.png")
        self.assertEqual(result, "提取的文字")

    @mock.patch("urllib.request.urlopen")
    def test_extract_empty_returns_none(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(content_bytes=b'{"message":{"content":"  "}}')
        mock_urlopen.return_value = mock_resp
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")):
            result = ocr_local.extract_text("test.png")
        self.assertIsNone(result)

    @mock.patch("urllib.request.urlopen")
    def test_extract_timeout_returns_none(self, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError
        with mock.patch("builtins.open", mock.mock_open(read_data=b"img")):
            result = ocr_local.extract_text("test.png")
        self.assertIsNone(result, "超时应降级返回 None 而非抛异常")

    def test_file_not_found_returns_none(self):
        result = ocr_local.extract_text("nonexistent_file.png")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
