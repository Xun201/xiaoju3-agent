"""OCR 模块单元测试（标准 mock 写法：@mock.patch("urllib.request.urlopen")）。

遵守队长指令：①不在测试里用 mock.patch.object(ocr_local.urllib.request,...)
②顶部装饰器 @mock.patch("urllib.request.urlopen") ③mock_resp 配置
__enter__.return_value = mock_resp 支持 with 语句。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

# M2.11.11 P0 事故锁：conftest 全局设 TEST_MODE=1——测试物理断发
# 但本测试需要 mock urlopen 返回（不是真发）——TEST_MODE 不影响 urlopen mock

# 2026-12-02 修正：根目录路径必须插在最前（insert(0) 后进先占），
# 否则 import ocr_local 命中 _dev 旧副本（无 OCR_ENABLED），测试测错模块。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_dev"))

import ocr_local
# 显式断言加载的是根目录版（含 OCR_ENABLED 开关），防 _dev 旧副本偷梁换柱
assert hasattr(ocr_local, "OCR_ENABLED"), \
    "import 到了 _dev/ocr_local.py 旧副本（无 OCR_ENABLED），路径顺序错误"

# 测试全程禁用网络（防止真发请求）
os.environ["OLLAMA_URL"] = "http://127.0.0.1:11434"

# 2026-12-02 起 OCR 默认关闭（OCR_ENABLED=0，老板拍板只留一个模型）。
# 测试用 mock.patch.dict 显式打开功能（OCR_ENABLED=1 + 模型名），
# 并补一组「默认关闭 → available/extract 都不可用」的锚。
_OPEN_STATE = {"OCR_ENABLED": "1", "OLLAMA_OCR_MODEL": "test-ocr-model"}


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
    """可用性探测（服务挂/模型缺失/正常/默认关闭）——标准装饰器写法。"""

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_ollama_down(self, mock_urlopen):
        mock_urlopen.side_effect = ConnectionRefusedError
        self.assertFalse(ocr_local.ocr_available())

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_ollama_up_no_model(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            models_json='{"models": [{"name": "other:model"}]}')
        mock_urlopen.return_value = mock_resp
        self.assertFalse(ocr_local.ocr_available())

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_ollama_up_model_present(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            models_json='{"models": [{"name": "test-ocr-model:latest"}]}')
        mock_urlopen.return_value = mock_resp
        self.assertTrue(ocr_local.ocr_available())

    @mock.patch("urllib.request.urlopen")
    def test_default_disabled(self, mock_urlopen):
        """2026-12-02 新锚：默认关闭态下，探测与提取都直接不可用，
        urlopen 全程不该被触达。"""
        mock_urlopen.return_value = _make_urlopen_mock(
            models_json='{"models": [{"name": "anything:latest"}]}')
        self.assertFalse(ocr_local.ocr_available())
        self.assertIsNone(ocr_local.extract_text("whatever.png"))
        mock_urlopen.assert_not_called()


class OcrExtractTests(unittest.TestCase):
    """文字提取（正常/空结果/超时/文件不存在）。

    旧版传不存在的 "test.png"：extract_text 首道 isfile 门早退返回 None，
    urlopen mock 全程未触达——success 红、empty/timeout 假绿（2026-11-03 复跑实锤）。
    根治=真实临时文件走完整链（isfile→open→b64→urlopen mock→解析），用后即清。
    2026-12-02 起每个用例用 mock.patch.dict 显式开 OCR（默认已关闭）。
    """

    def _temp_image(self):
        fd, path = tempfile.mkstemp(suffix=".png")
        with os.fdopen(fd, "wb") as f:
            f.write(b"fake-image-bytes")
        self.addCleanup(os.remove, path)
        return path

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_extract_success(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(
            content_bytes=json.dumps(
                {"message": {"content": "提取的文字"}}).encode("utf-8"))
        mock_urlopen.return_value = mock_resp
        result = ocr_local.extract_text(self._temp_image())
        self.assertEqual(result, "提取的文字")

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_extract_empty_returns_none(self, mock_urlopen):
        mock_resp = _make_urlopen_mock(content_bytes=b'{"message":{"content":"  "}}')
        mock_urlopen.return_value = mock_resp
        result = ocr_local.extract_text(self._temp_image())
        self.assertIsNone(result)

    @mock.patch.dict(os.environ, _OPEN_STATE)
    @mock.patch("urllib.request.urlopen")
    def test_extract_timeout_returns_none(self, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError
        result = ocr_local.extract_text(self._temp_image())
        self.assertIsNone(result, "超时应降级返回 None 而非抛异常")

    def test_file_not_found_returns_none(self):
        result = ocr_local.extract_text("nonexistent_file.png")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
