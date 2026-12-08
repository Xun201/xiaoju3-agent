"""意识包签名哈希链测试（2026-12-08，alethech 同思路落地）。

覆盖：
1. 正常包：导出带链 → 链校验通过、指纹一致、旧读取器 read_pack 不受包尾段影响
2. 篡改包：持有口令的攻击者改文件＋重算清单 SHA＋重打包后挂原链 → 拒绝并指名
3. 旧包：无链（旧版导出）→ 导入通过且如实报「此包无签名链」
4. 钉死公钥：换钥重签 → expected_fingerprint 对不上即拒
5. read_pack 兼容：带链包逐文件校验照旧工作
"""
import base64
import json
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import soul_pack
from soul_pack import (SoulPackError, build_chain_footer, parse_chain_footer,
                       verify_chain)

PASS = "口令-测试-123"


def _fake_collect(tmp_path, files=None):
    """collect_consciousness 替身：固定小样本，形状与真函数一致。"""
    picked = {
        "hindsight/mem_0001.json": b'{"id": "m1", "text": "chip"}',
        "hindsight/mem_0002.json": b'{"id": "m2", "text": "dale"}',
        "identity/profile.json": json.dumps(
            {"name": "小橘"}, ensure_ascii=False).encode("utf-8"),
    }
    if files:
        picked.update(files)
    summary = {"memory_files": 2, "memory_bytes": sum(
        len(v) for k, v in picked.items() if k.startswith("hindsight/")),
        "identity_files": sum(1 for k in picked
                              if not k.startswith("hindsight/")),
        "env_keys": 0, "warnings": []}
    return picked, [], summary


@pytest.fixture()
def chain_pack(tmp_path, monkeypatch):
    """导出一个带签名链的意识包，返回 (pack_path, manifest, files)。"""
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setattr(soul_pack, "collect_consciousness",
                        lambda **kw: _fake_collect(src))
    monkeypatch.setattr(soul_pack, "_signing_key_path",
                        lambda: str(tmp_path / "signing.key"))
    pack = str(tmp_path / "c.xj3soul")
    out = soul_pack.export_consciousness(
        pack, PASS, base_dir=str(src), include_light=True,
        light_entries=[{"id": "l1", "text": "灯", "created_at": "t1"}])
    manifest, files = soul_pack.read_pack(pack, PASS)
    return pack, manifest, files, out


def test_export_chain_footer_present_and_verifies(chain_pack):
    pack, manifest, files, out = chain_pack
    with open(pack, "rb") as f:
        blob = f.read()
    assert blob.count(b"XJ3CHAIN1") >= 1          # 包尾段存在
    doc = parse_chain_footer(blob)
    assert doc["algo"] == "ed25519"
    assert len(doc["entries"]) == len(manifest["files"])
    assert out["chain_fingerprint"] == doc["fingerprint"]
    res = verify_chain(pack, passphrase=PASS)
    assert res["present"] and res["ok"], res
    assert res["fingerprint"] == out["chain_fingerprint"]


def test_read_pack_ignores_footer(chain_pack):
    """旧读取器路径不受包尾段影响：逐文件校验照旧返回。"""
    pack, manifest, files, _ = chain_pack
    m2, f2 = soul_pack.read_pack(pack, PASS)
    assert m2["files"] == manifest["files"]
    assert set(f2) == set(files)


def test_tamper_reencrypted_pack_rejected(chain_pack, tmp_path):
    """持有口令的攻击者：改文件＋重算清单 SHA＋重打包＋挂原链 → 必拒。"""
    pack, manifest, files, _ = chain_pack
    with open(pack, "rb") as f:
        blob = f.read()
    footer_at = blob.index(b"XJ3CHAIN1")
    footer = blob[footer_at:]
    # 攻击者改内容并重算清单 SHA（骗过逐文件校验）
    tampered = dict(files)
    victim = "hindsight/mem_0001.json"
    tampered[victim] = b'{"id": "m1", "text": "EVIL"}'
    new_sha = soul_pack._sha256(tampered[victim])
    for item in manifest["files"]:
        if item["path"] == victim:
            item["sha256"] = new_sha
    blob2 = soul_pack.pack_bytes(tampered, manifest, PASS) + footer
    evil = str(tmp_path / "evil.xj3soul")
    with open(evil, "wb") as f:
        f.write(blob2)
    # 逐文件校验会过（SHA 重算过），但签名链必须抓住
    res = verify_chain(evil, passphrase=PASS)
    assert not res["ok"]
    assert victim in res["detail"] or "对不上" in res["detail"] or \
        "验签失败" in res["detail"], res
    with pytest.raises(SoulPackError, match="签名链校验失败"):
        soul_pack.import_consciousness(evil, PASS, str(tmp_path / "dst"))


def test_legacy_pack_no_chain_imports_with_notice(tmp_path):
    """旧版包（无包尾段）→ 导入通过，如实报「此包无签名链」。"""
    src = tmp_path / "src"
    src.mkdir()
    (src / "preference.json").write_text('{"tone": "warm"}',
                                         encoding="utf-8")
    picked, _ = soul_pack.collect_files(str(src))
    manifest = soul_pack.build_manifest(picked)
    blob = soul_pack.pack_bytes(picked, manifest, PASS)   # 无包尾段
    pack = str(tmp_path / "legacy.xj3soul")
    with open(pack, "wb") as f:
        f.write(blob)
    assert parse_chain_footer(blob) is None
    res = verify_chain(pack, passphrase=PASS)
    assert not res["present"] and "旧版" in res["detail"]
    rep = soul_pack.import_consciousness(pack, PASS, str(tmp_path / "dst"))
    assert rep["chain"]["present"] is False
    assert "旧版" in rep["chain"]["note"]


def test_resign_with_other_key_rejected_when_pinned(chain_pack, tmp_path):
    """攻击者换自己的钥重签链 → 指纹钉死时必须拒。"""
    from nacl.signing import SigningKey
    pack, manifest, files, out = chain_pack
    with open(pack, "rb") as f:
        blob = f.read()
    entries, head = soul_pack.build_chain(manifest)
    evil_sk = SigningKey.generate()
    signed = soul_pack._chain_signed_bytes(entries, head)
    sig = evil_sk.sign(signed).signature
    doc = {"algo": "ed25519",
           "pubkey": base64.b64encode(bytes(evil_sk.verify_key)).decode("ascii"),
           "fingerprint": soul_pack._sha256(bytes(evil_sk.verify_key))[:8],
           "created": manifest.get("created"), "entries": entries,
           "head": head,
           "signature": base64.b64encode(sig).decode("ascii")}
    doc_b = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    footer_at = blob.index(b"XJ3CHAIN1")
    blob2 = blob[:footer_at] + b"XJ3CHAIN1" + len(doc_b).to_bytes(4, "big") + doc_b
    evil = str(tmp_path / "resigned.xj3soul")
    with open(evil, "wb") as f:
        f.write(blob2)
    res = verify_chain(evil, passphrase=PASS,
                       expected_fingerprint=out["chain_fingerprint"])
    assert not res["ok"] and "指纹不匹配" in res["detail"], res
    # 不钉指纹时链与签名自洽会通过——这是设计内行为（收包方记录指纹才钉得住）
    res2 = verify_chain(evil, passphrase=PASS)
    assert res2["ok"], res2


def test_chain_covers_manifest_files_order(chain_pack):
    """链条目与 manifest.files 逐项对应（path+sha256）。"""
    pack, manifest, _, _ = chain_pack
    with open(pack, "rb") as f:
        blob = f.read()
    doc = parse_chain_footer(blob)
    assert [e["path"] for e in doc["entries"]] == \
        [i["path"] for i in manifest["files"]]
    assert [e["sha256"] for e in doc["entries"]] == \
        [i["sha256"] for i in manifest["files"]]
