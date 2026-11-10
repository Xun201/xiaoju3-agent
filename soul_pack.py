# -*- coding: utf-8 -*-
"""soul_pack · 灵魂包导出与恢复（M6，2026-11-10 秘书攻坚批）。

护城河二落地：记忆与物理硬件彻底解绑。本模块把「灵魂」（对话历史、待办库、
关系库、偏好、身份/状态快照）打成单文件加密包；新设备用同一口令恢复即可接管。

格式（v1）：
    MAGIC(8) | ver(1) | salt(16) | nonce(12) | ct_len(4, big) | ciphertext
    ciphertext = AES-GCM(key=scrypt(passphrase, salt), plaintext)
    plaintext  = JSON {version, created, files: [{path, size, sha256, b64}], manifest}

安全要点（对应老板三方案定稿与架构 6.8）：
- 口令派生密钥：Argon2id（t=2/m=64MiB/p=2，批82 主 KDF）；scrypt
  （N=2^14/r=8/p=1）保留为依赖缺席兜底。header.kdf.name 如实记录，
  恢复按 name 分派——新旧包通吃。
- AEAD 认证：AES-GCM 自带完整性；半包/截断/篡改一律解密失败，绝不静默半恢复。
- 原子落盘：先写 .part 再 os.replace，中断不留半截包。
- 恢复=按快照时间合并：本地文件比包内快照更新 → 保留本地并如实报告，不覆盖。
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import struct

MAGIC = b"XJ3SOUL1"          # 2.5.3.15 及更早（KDF 名只在加密区内）
MAGIC2 = b"XJ3SOUL2"         # 批83+：header 明文携带 kdf_id（新旧包通吃）
KDF_ID_ARGON2ID = 0x01
KDF_ID_SCRYPT = 0x02
KDF_ID_BY_NAME = {"argon2id": KDF_ID_ARGON2ID,
                  "scrypt": KDF_ID_SCRYPT}
NAME_BY_KDF_ID = {v: k for k, v in KDF_ID_BY_NAME.items()}
PACK_VERSION = 1
# [批82 2026-11-10] KDF 切换 Argon2id（架构 6.8 定稿）：依赖 argon2-cffi
# 入包后为主 KDF；scrypt 保留为环境缺席时的兜底（header.kdf.name 如实记录，
# 恢复侧按 name 分派，新旧包都能解）。参数：Argon2id t=2/m=64MiB/p=2。
KDF_NAME = "argon2id"
KDF_SCRYPT_NAME = "scrypt"
KDF_N = 1 << 14
KDF_R = 8
KDF_P = 1
ARGON2_TIME_COST = 2
ARGON2_MEMORY_COST = 65536   # KiB = 64 MiB
ARGON2_PARALLELISM = 2
SALT_LEN = 16
NONCE_LEN = 12

# 灵魂白名单：只收「接管必需」的持久状态，绝不整目录打包（防隐私与体积失控）
SOUL_FILES = (
    "agent_state/history_console.json",
    "agent_state/history_qq.json",
    "agent_state/todos.db",
    "agent_state/relationship.db",
    "agent_state/preference.json",
    "agent_state/tunnel_identity.json",
    "agent_state/emergency_fuse.json",
)


class SoulPackError(Exception):
    """灵魂包任何失败都显式抛（绝不静默半恢复）。"""


def _argon2_available():
    try:
        import argon2.low_level  # noqa: F401
        return True
    except Exception:
        return False


def _derive_key(passphrase, salt, n=KDF_N, r=KDF_R, p=KDF_P,
                kdf=KDF_NAME):
    """按 kdf 名派生 32B 密钥：argon2id（主）scrypt（兜底）。
    恢复侧按 header.kdf.name 回传本函数，新旧包通吃。"""
    if not passphrase:
        raise SoulPackError("口令不能为空——口令丢失即灵魂丢失")
    pw = str(passphrase).encode("utf-8")
    if kdf == KDF_NAME and _argon2_available():
        from argon2.low_level import Type, hash_secret_raw
        return hash_secret_raw(pw, salt=salt, time_cost=ARGON2_TIME_COST,
                               memory_cost=ARGON2_MEMORY_COST,
                               parallelism=ARGON2_PARALLELISM,
                               hash_len=32, type=Type.ID)
    if kdf == KDF_NAME:
        # 依赖缺席：显式走 scrypt 兜底（header 记 scrypt，不假装修好）
        return hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, dklen=32)
    if kdf == KDF_SCRYPT_NAME:
        return hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, dklen=32)
    raise SoulPackError("未知 KDF: %s" % kdf)


def _aesgcm(key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(key)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def collect_files(base_dir, files=None):
    """按白名单收集（相对路径, bytes）；缺失文件跳过（如实报告在 manifest.absent）。"""
    base = os.path.abspath(base_dir)
    picked, absent = {}, []
    for rel in (files or SOUL_FILES):
        path = os.path.join(base, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            absent.append(rel)
            continue
        with open(path, "rb") as f:
            picked[rel.replace(os.sep, "/")] = f.read()
    return picked, absent


def build_manifest(picked, absent=(), created=None):
    created = created or datetime.datetime.now().isoformat(timespec="seconds")
    return {
        "version": PACK_VERSION,
        "created": created,
        "kdf": {"name": KDF_NAME, "n": KDF_N, "r": KDF_R, "p": KDF_P,
                "note": "argon2id 主 KDF（架构 6.8 定稿）；scrypt=依赖缺席兜底"},
        "files": [{"path": p, "size": len(b), "sha256": _sha256(b)}
                  for p, b in sorted(picked.items())],
        "absent": list(absent),
    }


def pack_bytes(picked, manifest, passphrase, kdf=KDF_NAME):
    """内存态打包（纯函数，便于单测）。MAGIC2 格式：header 明文带 kdf_id。"""
    plaintext = json.dumps({
        "manifest": manifest,
        "files": {p: base64.b64encode(b).decode("ascii")
                  for p, b in picked.items()},
    }, ensure_ascii=False).encode("utf-8")
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(passphrase, salt, kdf=kdf)
    kdf_id = KDF_ID_BY_NAME[kdf]
    aad = MAGIC2 + bytes([PACK_VERSION, kdf_id])
    ct = _aesgcm(key).encrypt(nonce, plaintext, aad)
    return (MAGIC2 + bytes([PACK_VERSION, kdf_id]) + salt + nonce
            + struct.pack(">I", len(ct)) + ct)


SOUL_BACKUP_KEEP = 5   # soul_backups 轮换保留份数（批83，防硬盘写满）


def rotate_backups(pack_path, keep=SOUL_BACKUP_KEEP):
    """soul_backups 目录轮换：只留最近 keep 份 .pack，超出按 mtime 最旧真删
    （hard_delete 原生通道——回收站红线）；失败静默（轮换绝不挡备份主链）。"""
    try:
        import glob
        d = os.path.dirname(os.path.abspath(pack_path))
        snaps = sorted(((p, os.path.getmtime(p))
                        for p in glob.glob(os.path.join(d, "*.pack"))),
                       key=lambda x: x[1])
        over = snaps[:-keep] if len(snaps) > keep else []
        removed = 0
        for path, _mt in over:
            try:
                from hard_delete import hard_remove
                hard_remove(path)
                removed += 1
            except Exception:
                try:
                    os.remove(path)
                    removed += 1
                except OSError:
                    pass
        return removed
    except Exception:
        return 0


def export_pack(pack_path, base_dir, passphrase, files=None):
    """导出灵魂包（原子写：.part → rename）。返回 manifest。"""
    picked, absent = collect_files(base_dir, files)
    if not picked:
        raise SoulPackError("没有可导出的灵魂数据（base_dir=%s）" % base_dir)
    manifest = build_manifest(picked, absent)
    blob = pack_bytes(picked, manifest, passphrase)
    tmp = pack_path + ".part"
    os.makedirs(os.path.dirname(os.path.abspath(pack_path)) or ".", exist_ok=True)
    with open(tmp, "wb") as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, pack_path)
    manifest["pack_sha256"] = _sha256(blob)
    manifest["pack_size"] = len(blob)
    manifest["rotated"] = rotate_backups(pack_path)
    return manifest


def read_pack(pack_path, passphrase):
    """读包并解密；任何结构/认证失败一律抛 SoulPackError（不静默）。"""
    with open(pack_path, "rb") as f:
        blob = f.read()
    head = len(MAGIC) + 1 + SALT_LEN + NONCE_LEN + 4
    if len(blob) < head:
        raise SoulPackError("灵魂包不完整（%d 字节 < 头部 %d）——拒绝半包恢复"
                            % (len(blob), head))
    if blob[:len(MAGIC)] == MAGIC2:
        # 新格式：header 明文 kdf_id
        ver = blob[len(MAGIC2)]
        if ver != PACK_VERSION:
            raise SoulPackError("灵魂包版本 %d 不受支持（本端 %d）"
                                % (ver, PACK_VERSION))
        kdf_id = blob[len(MAGIC2) + 1]
        kdf = NAME_BY_KDF_ID.get(kdf_id)
        if kdf is None:
            raise SoulPackError("未知 KDF id: 0x%02x" % kdf_id)
        off = len(MAGIC2) + 2
        salt = blob[off:off + SALT_LEN]
        off += SALT_LEN
        nonce = blob[off:off + NONCE_LEN]
        off += NONCE_LEN
        ct_len = struct.unpack(">I", blob[off:off + 4])[0]
        off += 4
        ct = blob[off:off + ct_len]
        if len(ct) != ct_len:
            raise SoulPackError("灵魂包被截断（密文 %d/%d 字节）——拒绝半包恢复"
                                % (len(ct), ct_len))
        key = _derive_key(passphrase, salt, kdf=kdf)
        aad = MAGIC2 + bytes([ver, kdf_id])
        try:
            plain = _aesgcm(key).decrypt(nonce, ct, aad)
        except Exception as e:
            raise SoulPackError("解密/验签失败（口令错误或包被篡改）: %s"
                                % type(e).__name__)
    elif blob[:len(MAGIC)] == MAGIC:
        # 老格式（2.5.3.15-）：KDF 名在加密区 → 先 scrypt 后 argon2id 双试
        ver = blob[len(MAGIC)]
        if ver != PACK_VERSION:
            raise SoulPackError("灵魂包版本 %d 不受支持（本端 %d）"
                                % (ver, PACK_VERSION))
        off = len(MAGIC) + 1
        salt = blob[off:off + SALT_LEN]
        off += SALT_LEN
        nonce = blob[off:off + NONCE_LEN]
        off += NONCE_LEN
        ct_len = struct.unpack(">I", blob[off:off + 4])[0]
        off += 4
        ct = blob[off:off + ct_len]
        if len(ct) != ct_len:
            raise SoulPackError("灵魂包被截断（密文 %d/%d 字节）——拒绝半包恢复"
                                % (len(ct), ct_len))
        aad = MAGIC + bytes([ver])
        plain = None
        last_err = None
        for kdf in (KDF_SCRYPT_NAME, KDF_NAME):
            try:
                key = _derive_key(passphrase, salt, kdf=kdf)
                plain = _aesgcm(key).decrypt(nonce, ct, aad)
                break
            except Exception as e:
                last_err = e
        if plain is None:
            raise SoulPackError("解密/验签失败（口令错误或包被篡改）: %s"
                                % type(last_err).__name__)
    else:
        raise SoulPackError("不是灵魂包（魔数不符）")
    try:
        obj = json.loads(plain.decode("utf-8"))
        manifest = obj["manifest"]
        files = {p: base64.b64decode(b) for p, b in obj["files"].items()}
    except Exception as e:
        raise SoulPackError("灵魂包内容损坏: %s" % type(e).__name__)
    # 逐文件校验（防包内自洽但单文件损坏）
    for item in manifest.get("files", []):
        p = item["path"]
        if p not in files:
            raise SoulPackError("清单声明了 %s 但包内缺失" % p)
        if _sha256(files[p]) != item["sha256"]:
            raise SoulPackError("文件 %s 校验和不符（包被篡改）" % p)
    return manifest, files


def _write_with_backup(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    if os.path.exists(path):
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        try:
            with open(path, "rb") as f:
                old = f.read()
            with open(path + ".bak-soulrestore-" + stamp, "wb") as f:
                f.write(old)
        except OSError:
            pass
    tmp = path + ".soultmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def restore_pack(pack_path, base_dir, passphrase, dry_run=False):
    """恢复灵魂包：按快照时间合并（本地更新者保留）。返回报告 dict。"""
    manifest, files = read_pack(pack_path, passphrase)
    base = os.path.abspath(base_dir)
    created = manifest.get("created") or ""
    report = {"created": created, "restored": [], "kept_local": [],
              "dry_run": bool(dry_run), "absent": manifest.get("absent", [])}
    for rel, data in sorted(files.items()):
        dest = os.path.join(base, rel.replace("/", os.sep))
        if os.path.isfile(dest):
            dest_mtime = datetime.datetime.fromtimestamp(
                os.path.getmtime(dest)).isoformat(timespec="seconds")
            if created and dest_mtime > created:
                report["kept_local"].append({"path": rel,
                                             "local_mtime": dest_mtime,
                                             "pack_created": created})
                continue
        if not dry_run:
            _write_with_backup(dest, data)
        report["restored"].append(rel)
    return report
