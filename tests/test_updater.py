# -*- coding: utf-8 -*-
"""批145 自动更新器锚：验签/多源竞速/SHA 校验/待确认不静默装/资源热更回滚。"""
import base64
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import updater


def _sign_hex(version, sha256_hex, signing_key_hex):
    import nacl.signing
    import binascii
    sk = nacl.signing.SigningKey(binascii.unhexlify(signing_key_hex))
    msg = ("%s:%s" % (version, sha256_hex)).encode("utf-8")
    return binascii.hexlify(sk.sign(msg).signature).decode()


class SignatureTests(unittest.TestCase):
    def test_verify_roundtrip(self):
        sk_hex = "aa" * 32
        import nacl.signing
        import binascii
        pub = nacl.signing.SigningKey(binascii.unhexlify(sk_hex)).verify_key
        sha = hashlib.sha256(b"setup").hexdigest()
        sig = _sign_hex("2.5.3.25", sha, sk_hex)
        with mock.patch.object(updater, "UPDATE_PUBLIC_KEY_HEX",
                               pub.encode().hex()):
            self.assertTrue(updater._verify_signature("2.5.3.25", sha, sig))
            self.assertFalse(updater._verify_signature("2.5.3.26", sha, sig))
            self.assertFalse(updater._verify_signature(
                "2.5.3.25", sha, "00" * 64))


class ManifestTests(unittest.TestCase):
    def test_first_trusted_source_wins(self):
        sk_hex = "bb" * 32
        import nacl.signing
        import binascii
        pub_hex = nacl.signing.SigningKey(
            binascii.unhexlify(sk_hex)).verify_key.encode().hex()
        sha = hashlib.sha256(b"setup").hexdigest()
        good = {"version": "2.5.3.25", "sha256": sha,
                "sig": _sign_hex("2.5.3.25", sha, sk_hex)}
        calls = []

        def fake_fetch(url, timeout=8):
            calls.append(url)
            if "relay" in url:
                raise OSError("relay down")
            return good
        with mock.patch.dict(os.environ,
                             {"XIAOJU3_RELAY_VERSION_URL":
                              "http://relay/version/latest"}), \
             mock.patch.object(updater, "UPDATE_PUBLIC_KEY_HEX", pub_hex):
            m = updater.fetch_latest_manifest(fetch_json=fake_fetch)
        self.assertEqual(m["version"], "2.5.3.25")
        self.assertGreaterEqual(len(calls), 2)   # 中继挂了→下一个源接上

    def test_bad_signature_source_skipped(self):
        def fake_fetch(url, timeout=8):
            return {"version": "9.9.9.9", "sha256": "00", "sig": "bad"}
        self.assertIsNone(updater.fetch_latest_manifest(fetch_json=fake_fetch))


class RaceAndDownloadTests(unittest.TestCase):
    def test_probe_picks_first_alive(self):
        urls = ["http://a/x.exe", "http://b/x.exe", "http://c/x.exe"]

        def probe(url, timeout=4):
            if url.startswith("http://b"):
                return 200
            raise OSError("slow/dead")
        self.assertEqual(updater.probe_fastest_source(urls, probe=probe),
                         "http://b/x.exe")

    def test_download_sha_mismatch_rejects(self):
        tmp = tempfile.mkdtemp(prefix="upd_dl_")
        dest = os.path.join(tmp, "setup.exe")

        def fetch_range(url):
            yield b"hello"
        ok = updater.download_and_verify("http://x", "00" * 32, dest,
                                         fetch_range=fetch_range)
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(dest))   # 半包已删
        shutil.rmtree(tmp, ignore_errors=True)

    def test_download_ok(self):
        tmp = tempfile.mkdtemp(prefix="upd_dl2_")
        dest = os.path.join(tmp, "setup.exe")
        data = b"setup-bytes"
        sha = hashlib.sha256(data).hexdigest()

        def fetch_range(url):
            yield data
        ok = updater.download_and_verify("http://x", sha, dest,
                                         fetch_range=fetch_range)
        self.assertTrue(ok)
        self.assertEqual(open(dest, "rb").read(), data)
        shutil.rmtree(tmp, ignore_errors=True)


class StageConfirmTests(unittest.TestCase):
    def setUp(self):
        updater._STATE["pending_setup"] = None

    def test_stage_then_confirm_required(self):
        tmp = tempfile.mkdtemp(prefix="upd_stage_")
        data = b"setup"
        sha = hashlib.sha256(data).hexdigest()
        def fake_dl(url, sha, dest, fetch_range=None):
            open(dest, "wb").write(b"setup")
            return True
        with mock.patch.object(updater, "probe_fastest_source",
                               return_value="http://fast/x.exe"), \
             mock.patch.object(updater, "download_and_verify",
                               side_effect=fake_dl):
            path = updater.stage_setup_download(["http://fast/x.exe"], sha, tmp)
        self.assertTrue(path and os.path.isfile(path))
        self.assertEqual(updater.pending_update(), path)
        # 待确认 ≠ 安装：confirm 消费 pending 并只返回命令行（不执行）
        with mock.patch.object(updater, "pending_update",
                               return_value=path):
            cmd = updater.confirm_and_install()
        self.assertEqual(cmd[0], path)
        self.assertIn("/VERYSILENT", cmd)
        self.assertIsNone(updater._STATE["pending_setup"])   # 防重复确认

    def test_confirm_without_pending_returns_none(self):
        self.assertIsNone(updater.confirm_and_install())


class ResourceHotUpdateTests(unittest.TestCase):
    def setUp(self):
        self.res = tempfile.mkdtemp(prefix="upd_res_")
        self.data = tempfile.mkdtemp(prefix="upd_data_")
        with open(os.path.join(self.res, "console.js"), "wb") as f:
            f.write(b"old")

    def tearDown(self):
        shutil.rmtree(self.res, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)

    def _b64(self, data):
        return base64.b64encode(data).decode()

    def test_apply_and_rollback_restore(self):
        new = b"new-console-content"
        ok, err = updater.apply_resource_files(
            [{"path": "console.js", "content_b64": self._b64(new),
              "sha256": hashlib.sha256(new).hexdigest()}],
            self.res, data_root=self.data)
        self.assertTrue(ok, err)
        self.assertEqual(open(os.path.join(self.res, "console.js"), "rb").read(), new)
        # 模拟热更后损坏 → rollback 还原回 new 之前的 old
        with open(os.path.join(self.res, "console.js"), "wb") as f:
            f.write(b"corrupted")
        n = updater.restore_rollback(self.res, data_root=self.data)
        self.assertEqual(n, 1)
        self.assertEqual(open(os.path.join(self.res, "console.js"), "rb").read(),
                         b"old")

    def test_outside_whitelist_rejected(self):
        ok, err = updater.apply_resource_files(
            [{"path": "xiaoju3.exe", "content_b64": self._b64(b"x"),
              "sha256": hashlib.sha256(b"x").hexdigest()}],
            self.res, data_root=self.data)
        self.assertFalse(ok)
        self.assertIn("名单外", err)

    def test_sha_mismatch_whole_package_aborts(self):
        """任一文件校验失败=整包放弃（绝不半套）：好文件也不落盘。"""
        good = b"good-content"
        ok, err = updater.apply_resource_files(
            [{"path": "console.js", "content_b64": self._b64(good),
              "sha256": hashlib.sha256(good).hexdigest()},
             {"path": "index.html", "content_b64": self._b64(b"x"),
              "sha256": "deadbeef"}],
            self.res, data_root=self.data)
        self.assertFalse(ok)
        self.assertEqual(open(os.path.join(self.res, "console.js"), "rb").read(),
                         b"old")   # 好文件也没落（整包放弃）


if __name__ == "__main__":
    unittest.main()
