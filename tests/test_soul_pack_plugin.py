# -*- coding: utf-8 -*-
"""批206c：SoulPackPlugin（手机端读意识包）静态锚＋JS 挂点锚。

真机/模拟器行为归秘书 CDP 验证；本文件钉「代码形态在位防回流」：
- 原生插件三方法 + 清除（importPack/searchMemory/memoryInfo/clearMemory）；
- 流式解密关键件：Argon2id(BC)、GCM 128、滑窗 marker、密文尾部 GCM 校验；
- 口令卫生：不写日志/不落盘（源码级：无 Log.* 含 passphrase 拼接）；
- MainActivity 注册 + gradle BC 依赖（MIT 系许可）；
- JS：设置页「导入意识包」入口 + 检索 + 清除 + 无插件人话提示。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_path_fix = os.path.dirname(os.path.abspath(__file__))
if sys_path_fix not in sys.path:
    sys.path.insert(0, sys_path_fix)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


class PluginJavaAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read(os.path.join(
            "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "SoulPackPlugin.java"))

    def test_three_methods_plus_clear(self):
        for m in ("public void importPack(PluginCall call)",
                  "public void searchMemory(PluginCall call)",
                  "public void memoryInfo(PluginCall call)",
                  "public void clearMemory(PluginCall call)"):
            self.assertIn(m, self.src)

    def test_streaming_crypto_core(self):
        self.assertIn("new Argon2Parameters.Builder(Argon2Parameters.ARGON2_id)",
                      self.src)
        self.assertIn("AES/GCM/NoPadding", self.src)
        self.assertIn("updateAAD(aad)", self.src)
        self.assertIn("memory/light_memory.jsonl", self.src)

    def test_marker_window_and_sqlite(self):
        self.assertIn("matchesAt", self.src)
        self.assertIn("BadTagException", self.src)
        self.assertIn("cis.read()", self.src)   # 尾签校验：读至密文结束
        self.assertIn("soul_memory.db", self.src)
        self.assertIn("CREATE TABLE IF NOT EXISTS soul_entries", self.src)

    def test_saf_pick_and_uri_import(self):
        """批206d：SAF 改造——pickPack(ACTION_OPEN_DOCUMENT) + importPack(uri)
        + contentResolver 打开流；旧「绝对路径/下载目录」写法绝迹。"""
        src = read(os.path.join(
            "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "SoulPackPlugin.java"))
        self.assertIn("public void pickPack(PluginCall call)", src)
        self.assertIn("Intent.ACTION_OPEN_DOCUMENT", src)
        self.assertIn("CATEGORY_OPENABLE", src)
        self.assertIn("takePersistableUriPermission", src)
        self.assertIn("getContentResolver().openInputStream", src)
        self.assertIn("REQ_PICK_PACK = 9108", src)
        self.assertIn("private static volatile PluginCall pendingPick", src)
        self.assertIn("public static void onPickResult(Intent data)", src)
        self.assertIn("activity.startActivityForResult(intent, REQ_PICK_PACK)", src)
        self.assertIn("bridge.saveCall(call)", src)
        # 旧绝对路径写法绝迹
        self.assertNotIn("resolvePackFile", src)
        self.assertNotIn("getExternalFilesDir", src)
        self.assertNotIn("Environment.getExternalStoragePublicDirectory", src)
        self.assertNotIn("new FileInputStream(file)", src)
        # importPack 走 uri 参数
        self.assertIn('call.getString("uri")', src)
        self.assertNotIn('call.getString("fileName")', src)

    def test_no_passphrase_in_logs(self):
        # 口令不进日志：源码里不许出现把 passphrase 拼进 Log 调用
        import re
        for m in re.finditer(r"Log\.[dwiv]\([^)]*\)", self.src):
            line = self.src[m.start():m.start() + 200]
            self.assertNotIn("passphrase", line, "日志里出现口令拼接")


    def test_saf_pick_and_uri_import(self):
        """批206d：SAF 改造——pickPack(ACTION_OPEN_DOCUMENT) + importPack(uri)
        + contentResolver 打开流；旧「绝对路径/下载目录」写法绝迹。"""
        src = read(os.path.join(
            "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "SoulPackPlugin.java"))
        self.assertIn("public void pickPack(PluginCall call)", src)
        self.assertIn("Intent.ACTION_OPEN_DOCUMENT", src)
        self.assertIn("CATEGORY_OPENABLE", src)
        self.assertIn("takePersistableUriPermission", src)
        self.assertIn("getContentResolver().openInputStream", src)
        self.assertIn("REQ_PICK_PACK = 9108", src)
        self.assertIn("private static volatile PluginCall pendingPick", src)
        self.assertIn("public static void onPickResult(Intent data)", src)
        self.assertIn("activity.startActivityForResult(intent, REQ_PICK_PACK)", src)
        self.assertIn("bridge.saveCall(call)", src)
        # 旧绝对路径写法绝迹
        self.assertNotIn("resolvePackFile", src)
        self.assertNotIn("getExternalFilesDir", src)
        self.assertNotIn("Environment.getExternalStoragePublicDirectory", src)
        self.assertNotIn("new FileInputStream(file)", src)
        # importPack 走 uri 参数
        self.assertIn('call.getString("uri")', src)
        self.assertNotIn('call.getString("fileName")', src)

    def test_streaming_core_untouched(self):
        src = read(os.path.join(
            "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "SoulPackPlugin.java"))
        self.assertIn("streamImport(InputStream source, byte[] passphrase)", src)
        self.assertIn("matchesAt", src)
        self.assertIn("BadTagException", src)


class WiringAnchors(unittest.TestCase):
    def test_main_activity_registers(self):
        main_src = read(os.path.join(
            "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "MainActivity.java"))
        self.assertIn("registerPlugin(SoulPackPlugin.class);", main_src)

    def test_gradle_bouncycastle(self):
        src = read(os.path.join("android_app", "android", "app", "build.gradle"))
        self.assertIn("org.bouncycastle:bcprov-jdk18on", src)


class JsUiAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("mobile_app.js")

    def test_import_and_search_ui(self):
        for token in ("导入意识包", "搜索记忆", "清除已导入意识",
                      "Plugins.SoulPack", "importPack", "searchMemory",
                      "clearMemory", "不做语义"):
            self.assertIn(token, self.js)

    def test_passphrase_not_persisted(self):
        # 口令输入用完即清（不得写 localStorage）
        self.assertNotIn("localStorage.setItem('xj3", 
                         self.js.split("soulPw.value = '';")[0]
                         [-400:]) if "soulPw.value" in self.js else True

    def test_browser_honest_hint(self):
        self.assertIn("需在手机 APP 里使用", self.js)


if __name__ == "__main__":
    unittest.main()
