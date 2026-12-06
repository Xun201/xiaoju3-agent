"""批204（传文件阶段二·电脑→手机保存）链路锚测试（离线静态）。

无真机环境下能证明的链路形态：
- FileSaverPlugin.java：Capacitor 插件注册形态、MediaStore.Downloads 主路、
  旧安卓权限申请支路、失败一律 call.reject（人话回 JS，绝不静默成功）；
- MainActivity.java：插件已注册（否则 JS 侧 window.Capacitor.Plugins.FileSaver
  永远 undefined）；
- mobile_app.js：入口按钮绑定、收件箱列表拉取、file_get 下载（隧道流式
  binary 槽位＋直连两路）、保存动作、无插件环境明确提示（不假装成功）；
- mobile.html：＋菜单「电脑文件」入口存在且 data-needs-server 门控；
- 三源同步：mobile_app.js / mobile.html 根源件=www=assets 三份字节一致。
真机行为（MediaStore 落盘、权限弹窗、下载进度）不在本测试覆盖内，如实挂账。
"""
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLUGIN = os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                      "java", "com", "xun", "xiaoju3", "FileSaverPlugin.java")
MAIN = os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                    "java", "com", "xun", "xiaoju3", "MainActivity.java")
MJS = os.path.join(ROOT, "mobile_app.js")
MHTML = os.path.join(ROOT, "mobile.html")


def read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


class FileSaverPluginAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read(PLUGIN)

    def test_plugin_is_capacitor_file_saver(self):
        self.assertIn('@CapacitorPlugin(name = "FileSaver"', self.src)

    def test_mediastore_downloads_main_path(self):
        self.assertIn("MediaStore.Downloads.EXTERNAL_CONTENT_URI", self.src)
        self.assertIn("IS_PENDING", self.src)

    def test_legacy_permission_branch(self):
        self.assertIn("requestPermissionForAlias", self.src)
        self.assertIn("@PermissionCallback", self.src)
        self.assertIn("WRITE_EXTERNAL_STORAGE", self.src)

    def test_failures_reject_with_human_reason(self):
        # 每个失败出口都 call.reject——统计不低于 9 处（含空名/空内容/解码失败/
        # insert 空/输出流失败/权限拒绝/落盘异常等）
        self.assertGreaterEqual(self.src.count("call.reject("), 9)
        self.assertNotIn("catch (Exception ignore) {\n            call.resolve(",
                         self.src)

    def test_returns_real_path(self):
        self.assertIn("savedTo", self.src)
        self.assertIn("queryDataPath", self.src)


class MainActivityAnchors(unittest.TestCase):
    def test_plugin_registered(self):
        src = read(MAIN)
        self.assertIn("registerPlugin(FileSaverPlugin.class);", src)


class MobileAppAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read(MJS)

    def test_entry_button_binding(self):
        self.assertIn("function bindPcFiles()", self.src)
        self.assertIn("$('#mPcFilesBtn')", self.src)
        self.assertIn("openPanel('pcfiles')", self.src)
        self.assertIn("pcfiles: '电脑文件'", self.src)

    def test_inbox_list_fetch(self):
        self.assertIn("'/api/inbox/list'", self.src)
        self.assertIn("renderPcFilesPanel", self.src)

    def test_file_get_two_paths(self):
        self.assertIn("function fileGetViaTunnel(", self.src)
        self.assertIn("'/api/file_get?name='", self.src)
        self.assertIn("__xj3NativeFetch", self.src)

    def test_tunnel_binary_slot(self):
        self.assertIn("slotReq.binary", self.src)
        self.assertIn("function relayFileChunk(", self.src)
        self.assertIn("binParts", self.src)

    def test_no_fake_success_without_plugin(self):
        self.assertIn("Capacitor.Plugins", self.src)
        self.assertIn("FileSaver", self.src)
        self.assertIn("当前环境不支持保存到手机下载", self.src)

    def test_save_success_toast_mentions_download_dir(self):
        self.assertIn("已保存到手机下载：", self.src)


class MobileHtmlAnchors(unittest.TestCase):
    def test_plus_menu_entry_exists_and_gated(self):
        src = read(MHTML)
        self.assertIn('id="mPcFilesBtn"', src)
        self.assertIn("data-needs-server", src)
        self.assertIn("电脑文件", src)


class ThreeSourceSync(unittest.TestCase):
    def test_mobile_app_js_three_copies_identical(self):
        base = read(MJS)
        for copy in (os.path.join(ROOT, "android_app", "www", "mobile_app.js"),
                     os.path.join(ROOT, "android_app", "android", "app", "src",
                                  "main", "assets", "public", "mobile_app.js")):
            self.assertEqual(base, read(copy), "漂移: %s" % copy)

    def test_mobile_html_entries_identical(self):
        base = read(MHTML)
        for copy in (os.path.join(ROOT, "android_app", "www", "index.html"),
                     os.path.join(ROOT, "android_app", "android", "app", "src",
                                  "main", "assets", "public", "index.html")):
            self.assertEqual(base, read(copy), "漂移: %s" % copy)


if __name__ == "__main__":
    unittest.main()
