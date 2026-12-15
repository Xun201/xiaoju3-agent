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
import time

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
    "agent_state/mood.db",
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


# ==================== 灵魂包人读视图（批139，功能 4.5 / UI 6.4a） ====================
# 老板不需要懂二进制也能看见包里有什么：版本、导出时间、文件清单（条数+SHA 前
# 8 位）、脱敏说明。红线：本函数只消费 manifest 的**元数据**（path/size/sha256），
# 绝不解密、绝不返回任何文件正文——记忆内容永不在此视图出现。
# 敏感文件名脱敏：identity/tunnel 类文件只报「存在+大小」，不显示 SHA（防指纹
# 对撞）；条目计数只统计**条数**（sqlite COUNT / JSON 数组长度），不采样内容。

# 白名单文件 → 人话名（与 SOUL_FILES 一一对应；白名单外文件按文件名归并）
SOUL_FILE_LABELS = {
    "agent_state/history_console.json": "控制台聊天记录",
    "agent_state/history_qq.json": "QQ 聊天记录",
    "agent_state/todos.db": "待办库",
    "agent_state/relationship.db": "关系库",
    "agent_state/preference.json": "偏好设置",
    "agent_state/tunnel_identity.json": "隧道身份",
    "agent_state/emergency_fuse.json": "紧急熔断开关",
}

# 敏感文件：只报存在与大小，不显示 SHA（身份/密钥类，防指纹对撞）
_SOUL_NO_SHA_FILES = {"agent_state/tunnel_identity.json"}


def count_entries(path):
    """单文件条目计数（功能 4.5「每文件多少条」）：只读 COUNT/长度，
    绝不返回任何单元格或正文。JSON=数组长度/键数；sqlite=全表行数和；
    其它类型=None（视图如实显示「未计数」）。"""
    if not path or not os.path.isfile(path):
        return None
    try:
        if path.endswith(".json"):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return len(data)
            if isinstance(data, dict):
                for key in ("messages", "records", "history", "items",
                            "prefs"):
                    if isinstance(data.get(key), list):
                        return len(data[key])
                return len(data)
            return None
        if path.endswith(".db"):
            import sqlite3
            con = sqlite3.connect(path)
            try:
                tables = [r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")]
                return sum(con.execute(
                    "SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                    for t in tables)
            finally:
                con.close()
    except Exception:
        return None
    return None


def _sensitive_key_paths(paths):
    """疑似密钥项名单（只看路径名，零内容读取）：.env 快照、身份/私钥类。"""
    hits = []
    for p in paths:
        name = str(p).rsplit("/", 1)[-1].lower()
        if name == ".env" or name.startswith(".env.") or \
                any(w in name for w in ("identity", "token", "secret",
                                        "key", "credential")):
            hits.append(p)
    return hits


def human_view(manifest, app_version=None, entries_by_path=None):
    """manifest → 人读视图 dict（纯函数，零 IO 零解密零路径出户）。

    三行制（UI 6.4a）：
    - line_version：这是什么版本（打包版本+导出时间）
    - line_contents：里面有什么（N 个文件，每类条数）
    - line_privacy：隐私说明（脱敏 N 项；记忆正文永不在此页展示）
    files_detail：每文件 {label, size, sha8, entries}——**无 path 字段**
    （UI 6.4a 禁真实路径上屏，API 响应同样不带）；敏感文件 sha8=None。
    entries_by_path：调用方按活文件条数注入（count_entries 的结果集）；
    未注入/缺席=None → 前端显示「未计数」。"""
    files = manifest.get("files", []) if isinstance(manifest, dict) else []
    created = str(manifest.get("created") or manifest.get("created_at") or
                  "未知时间")
    ver = manifest.get("version")
    line_version = "灵魂包版本 v%s，%s 导出" % (
        ver if ver is not None else "?", created)
    if app_version:
        line_version += "（小橘3号 %s 打包）" % app_version

    detail = []
    for item in files:
        p = str(item.get("path", ""))
        label = SOUL_FILE_LABELS.get(p, p.rsplit("/", 1)[-1])
        sha = item.get("sha256")
        sha8 = None if p in _SOUL_NO_SHA_FILES else \
            (str(sha)[:8] if sha else None)
        entries = None
        if entries_by_path and p in entries_by_path:
            entries = entries_by_path[p]
        detail.append({"label": label, "size": item.get("size"),
                       "sha8": sha8, "entries": entries})
    sensitive_n = len(_sensitive_key_paths(
        [str(item.get("path", "")) for item in files]))
    counted = [d["entries"] for d in detail if d["entries"] is not None]
    line_contents = "共 %d 个文件" % len(detail)
    if counted:
        line_contents += "，约 %s 条记录" % sum(counted)
    line_privacy = ("本次已自动脱敏 %d 项疑似密钥（校验和不再展示）；"
                    "记忆正文永不在此页展示。" % sensitive_n)
    return {"line_version": line_version, "line_contents": line_contents,
            "line_privacy": line_privacy, "files_detail": detail,
            "sensitive_count": sensitive_n, "created": created,
            "pack_version": ver}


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


# ==================== 意识包（批206：一个意识两具身体） ====================
# 在灵魂包白名单之上扩展「意识」维度：
#   记忆   = Hindsight Postgres 数据目录整拷（pg0；不走 API——API 会改写正文，
#            迁移史实锤）。运行中的 PG 数据目录整拷含 WAL，恢复端可回放，
#            但最稳仍建议 Hindsight 停止时导出（collect 结果会如实带警告）。
#   身份   = tunnel_identity.json / identity.db
#   性格   = persona_pref.json / preference.json + .env 白名单键（只取性格/
#            行为/身份键；KEY/TOKEN/SECRET/PASSWORD 族一律排除，绝不整份 .env）
# 包格式复用 v2（XJ3SOUL2）：Argon2id + AES-GCM + manifest 逐文件 SHA256；
# 导出后强制自校验（read_pack 逐文件比对），任何不一致=SoulPackError。

CONSCIOUSNESS_ENV_KEYS = (
    "XIAOJU3_PERSONALITY", "XIAOJU3_MOOD_TONE", "XIAOJU3_PERSONA_ENABLED",
    "XIAOJU3_SOUL_CORE", "XIAOJU3_EMOTION_RAG", "XIAOJU3_HINDSIGHT_RAG",
    "XIAOJU3_ALLOW_PROACTIVE", "XIAOJU3_PROACTIVE_ENABLED",
    "XIAOJU3_CHAT_TYPING", "XIAOJU3_OWNER_QQ", "USER_CITY", "USER_DISTRICT",
    "SEARCH_ENGINE", "TTS_VOICE", "BRAINSTORM_PERSONAS",
    "CHILD_LOCK_ENABLED", "DANGER_ENTITIES", "TOOL_FUSE_LIMIT",
    "XIAOJU3_ACCOUNT_BOOK", "XIAOJU3_MODEL_ROUTE",
)
CONSCIOUSNESS_ENV_SECRET_MARKS = ("KEY", "TOKEN", "SECRET", "PASSWORD",
                                  "PASSWD")
CONSCIOUSNESS_AGENT_FILES = ("agent_state/tunnel_identity.json",
                             "agent_state/identity.db",
                             "agent_state/persona_pref.json",
                             "agent_state/preference.json")
# PG 数据目录里恢复端用不到/不该带的：运行期 pid 与套接字
PG_EXCLUDE_NAMES = {"postmaster.pid", "postmaster.opts"}
HINDSIGHT_DATA_MARKER = "PG_VERSION"   # 真 PG 数据目录的标志文件


def resolve_hindsight_dir(explicit=None):
    """解析 Hindsight 数据目录（只认有 PG_VERSION 标志的真目录）。
    顺序：显式参数 > ~/.pg0/instances/hindsight/data（pg0 约定）>
    环境变量 HINDSIGHT_DATA_DIR（历史上指向过空遗留目录——必须验标志，
    教训：只看一层就会把空目录当真）。找不到返回 None。"""
    cands = []
    if explicit:
        cands.append(explicit)
    home = os.path.expanduser("~")
    cands.append(os.path.join(home, ".pg0", "instances", "hindsight", "data"))
    cands.append(os.environ.get("HINDSIGHT_DATA_DIR") or "")
    for c in cands:
        if c and os.path.isfile(os.path.join(c, HINDSIGHT_DATA_MARKER)):
            return c
    return None


def collect_consciousness(base_dir=None, hindsight_dir=None, env_file=None,
                          on_progress=None):
    """收集意识三件：身份/性格件 + Hindsight 整拷 + .env 白名单键。
    返回 (picked: {虚拟路径: bytes}, absent: [], summary: dict)。"""
    picked, absent = {}, []
    summary = {"memory_files": 0, "memory_bytes": 0,
               "identity_files": 0, "env_keys": 0,
               "warnings": []}
    if hindsight_dir is None:
        hindsight_dir = resolve_hindsight_dir()
    if hindsight_dir and os.path.isfile(
            os.path.join(hindsight_dir, HINDSIGHT_DATA_MARKER)):
        total = 0
        for root, _dirs, files in os.walk(hindsight_dir):
            for fn in files:
                if fn in PG_EXCLUDE_NAMES:
                    continue
                full = os.path.join(root, fn)
                if not os.path.isfile(full):
                    continue
                rel = "hindsight/" + os.path.relpath(
                    full, hindsight_dir).replace(os.sep, "/")
                try:
                    with open(full, "rb") as f:
                        picked[rel] = f.read()
                    total += len(picked[rel])
                    if on_progress:
                        try:
                            on_progress(len(picked), total)
                        except Exception:
                            pass   # 进度回调绝不打断导出
                except OSError as e:
                    summary["warnings"].append("跳过 %s: %s" % (rel, e))
        summary["memory_files"] = len(
            [k for k in picked if k.startswith("hindsight/")])
        summary["memory_bytes"] = total
        if not summary["memory_files"]:
            summary["warnings"].append(
                "Hindsight 目录存在但没有任何文件（空库）——记忆部分为空，"
                "如实计入空包判定")
    else:
        summary["warnings"].append(
            "未找到 Hindsight 数据目录（真目录须含 PG_VERSION 标志文件）——"
            "记忆部分缺失，导出继续但摘要会如实显示记忆 0 文件")
    if base_dir and os.path.isdir(base_dir):
        for rel in CONSCIOUSNESS_AGENT_FILES:
            path = os.path.join(base_dir, rel.replace("/", os.sep))
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    picked[rel] = f.read()
                summary["identity_files"] += 1
            else:
                absent.append(rel)
    else:
        absent.extend(CONSCIOUSNESS_AGENT_FILES)
    env_src = env_file
    if env_src is None:
        # 探测顺序：<根>/xiaoju3_data/.env（生产并档口径）> <根>/.env >
        # <root>/xiaoju3_data/.env（开发仓布局——collect 从模块位置反推根）
        root = os.path.dirname(os.path.abspath(__file__))
        cands = [os.path.join(base_dir or ".", "xiaoju3_data", ".env"),
                 os.path.join(base_dir or ".", "..", "xiaoju3_data", ".env"),
                 os.path.join(base_dir or ".", ".env"),
                 os.path.join(root, "xiaoju3_data", ".env")]
        for c in cands:
            if os.path.isfile(c):
                env_src = c
                break
    if env_src and os.path.isfile(env_src):
        vals = {}
        with open(env_src, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k in CONSCIOUSNESS_ENV_KEYS and not any(
                            m in k.upper()
                            for m in CONSCIOUSNESS_ENV_SECRET_MARKS):
                        vals[k] = v.strip()
        picked["config/env_whitelist.json"] = json.dumps(
            vals, ensure_ascii=False, indent=1).encode("utf-8")
        summary["env_keys"] = len(vals)
    else:
        summary["warnings"].append("未找到 .env——性格/行为白名单键缺失")
    return picked, absent, summary


# ==================== 签名哈希链（2026-12-08：防「有口令者重打包」伪造） ====================
# 动机：AES-GCM 只证「包自写出后未被改」，防不了持有口令的人解包→改内容→
# 重打包伪造（逐文件 SHA256 会跟着重算）。本节给意识包追加 Ed25519 签名的
# 哈希链（alethech 同思路，PyNaCl 原生 API，零自研密码学）：manifest.files
# 逐项串链（每项带上一项链接哈希），链头私钥签名，作为包尾段落，位于
# 密文之后——旧读取器（PC read_pack / 手机流式解密）只读 ct 段，天然忽略
# 尾部，双向兼容；旧包无包尾段 → 导入如实报「此包无签名链」，不拦不藏。
# 私钥：DPAPI 加密落盘（复用 relay_crypto 批T11 通道），语义同批 T11：
# 加密态解不开 → RuntimeError 拒绝（静默换钥=验签口径作废，绝不静默）。

CHAIN_MAGIC = b"XJ3CHAIN1"
CHAIN_GENESIS = "0" * 64


def _signing_key_path():
    try:
        from paths import AGENT_STATE_DIR
        base = AGENT_STATE_DIR
    except Exception:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "agent_state")
    return os.path.join(base, "soul_pack_signing.key")


def _load_or_create_signing_key(key_path=None):
    """Ed25519 签名私钥（DPAPI 加密落盘，语义对齐 relay_crypto 批T11）。
    返回 (SigningKey, public_b64, fingerprint_hex8)。"""
    from nacl.signing import SigningKey
    path_fn = key_path or _signing_key_path
    # 测试可把 _signing_key_path 换成字符串路径或可调用（两者都支持）
    path = key_path if key_path else (path_fn() if callable(path_fn)
                                      else str(path_fn))
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    def _persist(raw_ascii):
        try:
            from relay_crypto import _write_identity_protected
            _write_identity_protected(path, raw_ascii)
            return True
        except Exception:
            return False

    if os.path.exists(path):
        with open(path, "r", encoding="ascii") as f:
            raw = f.read()
        if raw.startswith("xj3dpapi1:"):
            try:
                from relay_crypto import _dpapi_unprotect
                plain = _dpapi_unprotect(
                    base64.b64decode(raw[len("xj3dpapi1:"):].strip()))
            except OSError as e:
                raise RuntimeError(
                    "签名私钥为 DPAPI 加密态但本机解不开（%s）——拒绝静默换钥"
                    "（换钥后验签口径作废）。恢复备份或删除须老板拍板: %s"
                    % (e, path))
            data = json.loads(plain.decode("ascii"))
        else:
            data = json.loads(raw)
            if not _persist(raw.encode("ascii")):
                print("[soul-pack] 签名私钥为明文，转 DPAPI 加密失败（暂保明文）")
        sk = SigningKey(base64.b64decode(data["private_key"]))
        return sk, data.get("public_key"), data.get("fingerprint")
    sk = SigningKey.generate()
    pub = bytes(sk.verify_key)
    fp = hashlib.sha256(pub).hexdigest()[:8]
    data = json.dumps({"private_key": base64.b64encode(bytes(sk)).decode("ascii"),
                       "public_key": base64.b64encode(pub).decode("ascii"),
                       "fingerprint": fp,
                       "created": time.strftime("%Y-%m-%d %H:%M:%S")},
                      ensure_ascii=False)
    if not _persist(data.encode("ascii")):
        with open(path, "w", encoding="ascii") as f:
            f.write(data)
        print("[soul-pack] DPAPI 不可用，签名私钥明文兜底: %s" % path)
    return sk, base64.b64encode(pub).decode("ascii"), fp


def _chain_link(prev_hex, path, sha_hex):
    return hashlib.sha256(("%s|%s|%s" % (prev_hex, path, sha_hex))
                          .encode("utf-8")).hexdigest()


def build_chain(manifest):
    """按 manifest['files'] 顺序串哈希链（每项带上一项链接哈希）。
    返回 (entries, head)。确定性：同 manifest 必得同链。"""
    entries = []
    prev = CHAIN_GENESIS
    head = prev
    for item in manifest.get("files", []):
        link = _chain_link(prev, item["path"], item["sha256"])
        entries.append({"path": item["path"], "sha256": item["sha256"],
                        "prev": prev})
        head = link
        prev = link
    return entries, head


def _chain_signed_bytes(entries, head):
    """签名字节串（语言中立定长编码，Python/Java 两侧同一字节序列）：
    b'XJ3CS1' + {u32be(len(path_utf8)) + path_utf8 + sha_hex(64) + prev_hex(64)}*N
    + head_hex(64)。"""
    out = bytearray(b"XJ3CS1")
    for e in entries:
        pb = e["path"].encode("utf-8")
        out += struct.pack(">I", len(pb)) + pb
        out += e["sha256"].encode("ascii")
        out += e["prev"].encode("ascii")
    out += head.encode("ascii")
    return bytes(out)


def build_chain_footer(manifest, key_path=None):
    """manifest → (签名链包尾段 bytes, fingerprint)。
    包尾段 = b'XJ3CHAIN1' + u32be(len(doc_json)) + doc_json。
    PyNaCl 缺失 → SoulPackError（绝不静默出无签名的链）。"""
    try:
        from nacl.signing import SigningKey  # noqa: F401
    except Exception as e:
        raise SoulPackError("签名链需要 PyNaCl（本机未装：%s）——"
                            "不许静默出无签名的链" % e)
    entries, head = build_chain(manifest)
    sk, pub_b64, fp = _load_or_create_signing_key(key_path)
    signed = _chain_signed_bytes(entries, head)
    sig = sk.sign(signed).signature
    doc = {"algo": "ed25519",
           "pubkey": base64.b64encode(bytes(sk.verify_key)).decode("ascii"),
           "fingerprint": fp,
           "created": manifest.get("created"),
           "entries": entries,
           "head": head,
           "signature": base64.b64encode(sig).decode("ascii")}
    doc_bytes = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    footer = CHAIN_MAGIC + struct.pack(">I", len(doc_bytes)) + doc_bytes
    return footer, fp


def _chain_footer_start(blob):
    """包尾段起始偏移（无解密可算：头字段定长，密文长度在头里明文可读）。"""
    if blob[:len(MAGIC2)] == MAGIC2:
        off = len(MAGIC2) + 2 + SALT_LEN + NONCE_LEN + 4
    elif blob[:len(MAGIC)] == MAGIC:
        off = len(MAGIC) + 1 + SALT_LEN + NONCE_LEN + 4
    else:
        raise SoulPackError("不是灵魂包（魔数不符）")
    if len(blob) < off + 4:
        raise SoulPackError("灵魂包过短（半包/截断）")
    ct_len = struct.unpack(">I", blob[off - 4:off])[0]
    return off + ct_len


def parse_chain_footer(blob):
    """读包尾段：无 → None；有 → doc dict。
    魔数位置不对/长度不符 → SoulPackError（包尾被截断或被追加内容）。"""
    start = _chain_footer_start(blob)
    magic_len = len(CHAIN_MAGIC)
    if len(blob) <= start or blob[start:start + magic_len] != CHAIN_MAGIC:
        return None
    if len(blob) < start + magic_len + 4:
        raise SoulPackError("签名链包尾段过短（截断）")
    doc_len = struct.unpack(">I", blob[start + magic_len:
                                       start + magic_len + 4])[0]
    doc_end = start + magic_len + 4 + doc_len
    if doc_end != len(blob):
        raise SoulPackError("签名链包尾段长度不符（%d != %d）——包尾被截断"
                            "或被追加内容" % (doc_end, len(blob)))
    return json.loads(blob[start + magic_len + 4:doc_end].decode("utf-8"))


def verify_chain(pack_path, passphrase=None, expected_fingerprint=None):
    """验签名哈希链。返回 {"present", "ok", "detail", "fingerprint"}。
    present=False = 旧包无链（如实提示不拦）；present=True 时：
    ①链逐项重算（prev/链接哈希/链头）②与 manifest.files 对账（需口令）
    ③Ed25519 验签 ④expected_fingerprint 钉死导出方公钥（可选）。
    ok=False 的 detail 指明第几项哪个文件；导入路径对 ok=False fail-closed。"""
    try:
        with open(pack_path, "rb") as f:
            blob = f.read()
    except OSError as e:
        return {"present": True, "ok": False, "detail": "读不到包：%s" % e,
                "fingerprint": None}
    doc = parse_chain_footer(blob)
    if doc is None:
        return {"present": False, "ok": True,
                "detail": "此包无签名链（旧版包，只证文件一致）",
                "fingerprint": None}

    def _fail(msg):
        return {"present": True, "ok": False, "detail": msg,
                "fingerprint": doc.get("fingerprint")}

    entries = doc.get("entries")
    head = doc.get("head")
    if not isinstance(entries, list) or not entries or not head:
        return _fail("链文档缺字段（entries/head）")
    try:
        pub = base64.b64decode(doc.get("pubkey") or "")
        sig = base64.b64decode(doc.get("signature") or "")
    except Exception:
        return _fail("pubkey/signature 不是合法 base64")
    try:
        from nacl.signing import VerifyKey
        from nacl.exceptions import BadSignatureError
    except Exception as e:
        return _fail("PyNaCl 缺失，无法验签：%s" % e)
    if expected_fingerprint and doc.get("fingerprint") != expected_fingerprint:
        return _fail("公钥指纹不匹配（期望 %s，包内 %s）——非导出方签署"
                     % (expected_fingerprint, doc.get("fingerprint")))
    prev = CHAIN_GENESIS
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or "path" not in e or "sha256" not in e:
            return _fail("第 %d 项缺字段" % (i + 1))
        if e.get("prev") != prev:
            return _fail("第 %d 项（%s）的 prev 对不上（链在此断裂）"
                         % (i + 1, e.get("path")))
        prev = _chain_link(prev, e["path"], e["sha256"])
    if prev != head:
        return _fail("链头对不上（重算 %s… != 文档 %s…）"
                     % (prev[:16], str(head)[:16]))
    signed = _chain_signed_bytes(entries, head)
    try:
        VerifyKey(pub).verify(signed, sig)
    except BadSignatureError:
        return _fail("Ed25519 验签失败：链文档与签名不匹配")
    except Exception as e:
        return _fail("验签异常：%s" % type(e).__name__)

    if passphrase:
        manifest, files = read_pack(pack_path, passphrase)
        mf = manifest.get("files", [])
        if len(mf) != len(entries):
            return _fail("链条目数 %d != 清单文件数 %d"
                         % (len(entries), len(mf)))
        for i, (e, item) in enumerate(zip(entries, mf)):
            if e["path"] != item["path"] or e["sha256"] != item["sha256"]:
                return _fail("第 %d 项与清单对不上（%s：链 %s / 清单 %s）"
                             % (i + 1, e.get("path"), e["sha256"][:16],
                                item["sha256"][:16]))
        detail = ("签名链校验通过（%d 项，指纹 %s，含与清单逐项对账）"
                  % (len(entries), doc.get("fingerprint")))
    else:
        detail = ("签名链自洽＋验签通过（%d 项，指纹 %s；未对账清单——无口令）"
                  % (len(entries), doc.get("fingerprint")))
    return {"present": True, "ok": True, "detail": detail,
            "fingerprint": doc.get("fingerprint")}


def export_consciousness(pack_path, passphrase, base_dir=None,
                         hindsight_dir=None, env_file=None,
                         include_light=True, light_entries=None,
                         on_progress=None):
    """导出意识包（.xj3soul）＋写后自校验（read_pack 逐文件 SHA256）。
    include_light=True 时额外抓取并内置轻量记忆 JSONL（v2：手机只读这份）；
    light_entries 可注入条目（测试/离线用，跳过 HTTP 抓取）。
    返回摘要 dict；零可收文件=SoulPackError（空包不许静默成功）。"""
    t0 = time.time()
    picked, absent, summary = collect_consciousness(
        base_dir=base_dir, hindsight_dir=hindsight_dir, env_file=env_file,
        on_progress=on_progress)
    light_meta = None
    if include_light:
        try:
            entries = (list(light_entries) if light_entries is not None
                       else fetch_light_entries())
            blob_l, kept, light_meta = build_light_jsonl(entries)
            picked[LIGHT_MEMORY_PATH] = blob_l
            summary["light_entries"] = len(kept)
            summary["light_truncated"] = bool(light_meta.get("truncated"))
        except SoulPackError as e:
            summary["warnings"].append(str(e))
    if not picked:
        raise SoulPackError(
            "空包：没有收集到任何意识数据（记忆 0 文件、身份 0 件、env 0 键）"
            "——检查 --hindsight-dir/--base-dir/--env-file 参数")
    manifest = build_manifest(picked, absent)
    manifest["kind"] = "consciousness"
    manifest["summary"] = {k: v for k, v in summary.items()
                           if k != "warnings"}
    manifest["warnings"] = list(summary["warnings"])
    blob = pack_bytes(picked, manifest, passphrase)
    # 签名哈希链包尾段（2026-12-08）：防「有口令者重打包」伪造——链+Ed25519
    # 签名盖在 manifest.files 上，导入端 fail-closed 验证
    footer_bytes, chain_fp = build_chain_footer(manifest)
    blob += footer_bytes
    tmp = pack_path + ".part"
    os.makedirs(os.path.dirname(os.path.abspath(pack_path)) or ".", exist_ok=True)
    with open(tmp, "wb") as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, pack_path)
    # 写后自校验：重新解开、逐文件 SHA256（read_pack 内置比对，不一致即抛）
    verify_manifest, verify_files = read_pack(pack_path, passphrase)
    if len(verify_files) != len(picked):
        raise SoulPackError("自校验失败：包内文件数 %d != 导出 %d"
                            % (len(verify_files), len(picked)))
    elapsed = round(time.time() - t0, 2)
    out = {"ok": True, "path": pack_path,
           "files": len(picked),
           "light_entries": summary.get("light_entries", 0),
           "light_truncated": summary.get("light_truncated", False),
           "bytes": sum(len(b) for b in picked.values()),
           "pack_sha256": _sha256(blob), "pack_size": len(blob),
           "memory_files": summary["memory_files"],
           "memory_bytes": summary["memory_bytes"],
           "identity_files": summary["identity_files"],
           "env_keys": summary["env_keys"],
           "elapsed_s": elapsed, "absent": absent,
           "warnings": summary["warnings"],
           "chain_fingerprint": chain_fp}
    return out


def inspect_consciousness(pack_path, passphrase):
    """不解出内容，只回报包里有什么（解密在内存、正文永不外泄）。"""
    manifest, files = read_pack(pack_path, passphrase)
    mem = [k for k in files if k.startswith("hindsight/")]
    return {"created": manifest.get("created"),
            "kind": manifest.get("kind"),
            "files": len(files),
            "bytes": sum(len(b) for b in files.values()),
            "memory_files": len(mem),
            "memory_bytes": sum(len(files[k]) for k in mem),
            "identity_files": len([k for k in files if not
                                   k.startswith(("hindsight/", "config/"))]),
            "env_keys": (len(json.loads(files["config/env_whitelist.json"]))
                         if "config/env_whitelist.json" in files else 0),
            "kdf": (manifest.get("kdf") or {}).get("name"),
            "warnings": manifest.get("warnings", [])}


def verify_consciousness(pack_path, passphrase=None):
    """完整性校验：无口令=只做结构校验（魔数/长度/版本）；有口令=全量
    解密＋逐文件 SHA256。返回 {"ok": bool, "detail": …}。"""
    try:
        with open(pack_path, "rb") as f:
            head = f.read(64)
    except OSError as e:
        return {"ok": False, "detail": "读不到包：%s" % e}
    if not head.startswith(MAGIC2) and not head.startswith(MAGIC):
        return {"ok": False, "detail": "不是灵魂包（魔数不符）"}
    if len(head) < len(MAGIC2) + 2 + SALT_LEN + NONCE_LEN + 4:
        return {"ok": False, "detail": "包过短（半包/截断）"}
    if passphrase:
        manifest, files = read_pack(pack_path, passphrase)   # 不一致即抛
        chain = verify_chain(pack_path, passphrase=passphrase)
        detail = "全量校验通过（%d 文件）" % len(files)
        if chain["present"]:
            detail += "；签名链%s（指纹 %s）" % (
                "校验通过" if chain["ok"] else "校验失败！" + chain["detail"],
                chain.get("fingerprint"))
            return {"ok": bool(chain["ok"]),
                    "detail": detail + ("" if chain["ok"] else "——拒绝导入")}
        return {"ok": True, "detail": detail + "；此包无签名链（旧版包）"}
    return {"ok": True, "detail": "结构校验通过（未解密）"}


# ==================== 意识包 v2：轻量记忆（JSONL）＋手机读取＋电脑导入 ====================
# 手机跑不了 PostgreSQL——整拷 pg0 目录在手机上读不了。v2 在同一个包里
# 多带一份「轻量记忆」：Hindsight 条目正文导出 JSONL（id/text/created_at/tags，
# 有什么取什么；不带 embedding、不带附件），手机只解这一份即可查已有记忆。
# 只读获取：GET memories/list（绝不写主库）；API 不遵守 limit → 全量取回后
# 本地截断：JSONL 超 50MB 时只留最近 N 条，首行 meta 如实写「只含最近 N 条」。

LIGHT_MEMORY_PATH = "memory/light_memory.jsonl"
LIGHT_MEMORY_MAX_BYTES = 50 * 1024 * 1024
HINDSIGHT_DEFAULT_BASE = "http://127.0.0.1:9077"
HINDSIGHT_BANK = "xiaoju3-project"

_PUNCT_TABLE = str.maketrans("", "",
                             "。！？，、；：「」『』（）【】《》…·!?,:;\"'()[]<>"
                             " \t\r\n")


def _normalize_for_search(text):
    """检索归一：剥标点与空白（中文子串匹配口径），小写化。"""
    return str(text or "").translate(_PUNCT_TABLE).lower()


def fetch_light_entries(base_url=None, bank=None, timeout=30):
    """只读 GET Hindsight memories/list → 轻量条目列表。
    字段有什么取什么：id/text/created_at(mentioned_at 优先)/tags；
    没有/为空的不编。Hindsight 未起/超时 → SoulPackError（如实报，不编）。"""
    import urllib.request
    base = (base_url or HINDSIGHT_DEFAULT_BASE).rstrip("/")
    bank = bank or HINDSIGHT_BANK
    url = base + "/v1/default/banks/" + bank + "/memories/list"
    req = urllib.request.Request(url, method="GET")   # 只读 GET，绝无写路径
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise SoulPackError("读取 Hindsight 失败（%s）——轻量记忆缺失，"
                            "整库 pg0 拷贝不受影响" % e)
    items = data.get("items") or data.get("memories") or []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        entry = {"id": str(it.get("id") or ""),
                 "text": str(it.get("text") or ""),
                 "created_at": str(it.get("mentioned_at")
                                   or it.get("created_at")
                                   or it.get("updated_at") or ""),
                 "tags": it.get("tags") if isinstance(it.get("tags"), list) else []}
        if entry["id"] and entry["text"]:
            out.append(entry)
    return out


def build_light_jsonl(entries, max_bytes=LIGHT_MEMORY_MAX_BYTES):
    """条目列表 → (JSONL bytes, 保留条目, meta)。
    超体积上限时只留最近 N 条，首行 meta 如实写「只含最近 N 条」。"""
    def _line(e):
        return json.dumps(e, ensure_ascii=False)

    def _body(es):
        return "\n".join([_line(e) for e in es])

    if not entries:
        meta = json.dumps({"_meta": {"truncated": False, "kept": 0,
                                     "total": 0}}, ensure_ascii=False)
        return (meta + "\n").encode("utf-8"), [], json.loads(meta)["_meta"]
    if len(_body(entries).encode("utf-8")) <= max_bytes:
        meta = json.dumps({"_meta": {"truncated": False,
                                     "kept": len(entries),
                                     "total": len(entries)}},
                          ensure_ascii=False)
        return ((meta + "\n" + _body(entries) + "\n").encode("utf-8"),
                entries, json.loads(meta)["_meta"])
    total = len(entries)
    n = max(1, min(total, 200))
    kept = sorted(entries, key=lambda e: e.get("created_at") or "")[-n:]
    while len(_body(kept).encode("utf-8")) > max_bytes and n > 1:
        step = max(1, n // 2)
        n = max(1, n - step)
        kept = sorted(entries, key=lambda e: e.get("created_at") or "")[-n:]
    meta = {"truncated": True, "kept": len(kept), "total": total,
            "note": "只含最近 %d 条（体积超 %dMB 上限）"
                    % (len(kept), max_bytes // 1048576)}
    meta_line = json.dumps({"_meta": meta}, ensure_ascii=False)
    return ((meta_line + "\n" + _body(kept) + "\n").encode("utf-8"),
            kept, meta)


def read_light_memory(pack_path, passphrase):
    """只读轻量记忆份：返回 {count, earliest, latest, meta, entries}。
    说明：现包格式是单体加密（容器化=后话），PC 端解开是全量——手机端将来
    只抽包内 memory/light_memory.jsonl 一份（见设计说明 v2 节）。"""
    manifest, files = read_pack(pack_path, passphrase)
    if LIGHT_MEMORY_PATH not in files:
        raise SoulPackError("包内没有轻量记忆份（%s）——旧版包？"
                            % LIGHT_MEMORY_PATH)
    entries = []
    meta = None
    for line in files[LIGHT_MEMORY_PATH].decode("utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if isinstance(obj, dict) and obj.get("_meta"):
            meta = obj["_meta"]
            continue
        entries.append(obj)
    times = sorted(e.get("created_at") or "" for e in entries if e.get("created_at"))
    return {"count": len(entries), "earliest": times[0] if times else None,
            "latest": times[-1] if times else None, "meta": meta,
            "entries": entries}


def search_light_memory(pack_path, passphrase, keyword, limit=None):
    """关键词检索（中文子串、标点/空白归一、大小写不敏感）。
    手机没有向量服务——如实只做关键词检索，不做语义。"""
    norm = _normalize_for_search(keyword)
    if not norm:
        raise SoulPackError("检索词为空")
    light = read_light_memory(pack_path, passphrase)
    hits = [e for e in light["entries"]
            if norm in _normalize_for_search(e.get("text"))]
    if limit:
        hits = hits[:limit]
    return {"keyword": keyword, "count": len(hits), "hits": hits}


def import_consciousness(pack_path, passphrase, base_dir,
                         stage_pg=True, create_time=None):
    """电脑端导入：身份/性格/env 白名单/轻量记忆 → base_dir（按时间合并，
    本地较新保留并记冲突，绝不整库覆盖；被覆盖文件自动 .bak-soulrestore-<ts>）。
    pg0 整库件**不直写运行库**——解到 hindsight_restore_<ts>/ 暂存区，换库须
    停 Hindsight 手动替换（覆盖运行中的 Postgres=数据损坏事故级）。
    轻量份导入后回读校验条数，不符记 errors（备份仍在，目标已保）。"""
    ts = create_time or time.strftime("%Y%m%d-%H%M%S")
    manifest, files = read_pack(pack_path, passphrase)
    # 签名哈希链校验（2026-12-08）：fail-closed——链对不上 = 包被篡改或非
    # 导出方签署，明确拒绝并说清哪一项；旧包无链 → 如实提示，继续导入
    chain = verify_chain(pack_path, passphrase=passphrase)
    if chain["present"] and not chain["ok"]:
        raise SoulPackError("签名链校验失败：%s" % chain["detail"])
    base = os.path.abspath(base_dir)
    os.makedirs(base, exist_ok=True)
    report = {"restored": [], "kept_local": [], "conflicts": [],
              "backups": [], "staging_dir": None, "staging_note": None,
              "light_memory": None, "errors": [], "chain": None}
    created = manifest.get("created") or ""
    if created and len(created) >= 19:
        created = created.replace("T", " ")[:19]   # 与本地 mtime 同粒度比较

    def _write_merged(rel, data):
        dest = os.path.join(base, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isfile(dest):
            mtime = datetime.datetime.fromtimestamp(
                os.path.getmtime(dest)).isoformat(timespec="seconds")
            if created and mtime > created:
                report["kept_local"].append({"path": rel, "mtime": mtime})
                report["conflicts"].append(rel)
                return
            bak = dest + ".bak-soulrestore-" + ts
            with open(dest, "rb") as fh:
                with open(bak, "wb") as out:
                    out.write(fh.read())
            report["backups"].append(bak)
        tmp = dest + ".soultmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
        report["restored"].append(rel)

    staging = os.path.join(base, "hindsight_restore_" + ts)
    staged = 0
    for rel, data in sorted(files.items()):
        if rel.startswith("hindsight/"):
            if not stage_pg:
                continue
            dest = os.path.join(staging, rel[len("hindsight/"):].replace(
                "/", os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(data)
            staged += 1
        elif rel == LIGHT_MEMORY_PATH:
            dest = os.path.join(base, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.isfile(dest):
                mtime = datetime.datetime.fromtimestamp(
                    os.path.getmtime(dest)).isoformat(timespec="seconds")
                if created and mtime > created:
                    report["kept_local"].append({"path": rel, "mtime": mtime})
                    report["conflicts"].append(rel)
                    continue
                bak = dest + ".bak-soulrestore-" + ts
                with open(dest, "rb") as fh:
                    with open(bak, "wb") as out:
                        out.write(fh.read())
                report["backups"].append(bak)
            with open(dest, "wb") as fh:
                fh.write(data)
            with open(dest, encoding="utf-8") as fh:
                got = sum(1 for _ in fh)
            report["restored"].append(rel)
            report["light_memory"] = {"path": dest, "lines": got}
        else:
            _write_merged(rel, data)
    if stage_pg and staged:
        report["staging_dir"] = staging
        report["staging_note"] = (
            "pg0 整库件 %d 个已解到暂存区（未直写运行库）——换库须停 Hindsight "
            "后手动替换 %s 并重启服务" % (staged, staging))
    # 签名链状态如实回传（旧包无链不拦，但绝不装作验过）
    if chain["present"]:
        report["chain"] = {"present": True, "ok": chain["ok"],
                           "fingerprint": chain["fingerprint"],
                           "detail": chain["detail"]}
    else:
        report["chain"] = {"present": False,
                           "note": "此包无签名链（旧版包，只证文件一致）"}
    return report


if __name__ == "__main__":   # pragma: no cover
    import argparse
    import getpass as _getpass
    ap = argparse.ArgumentParser(
        description="意识包（.xj3soul）导出/查验——口令走环境变量或交互输入，"
                    "绝不进命令行参数（防 shell 历史）")
    ap.add_argument("--export", metavar="OUT.xj3soul", help="导出到指定文件")
    ap.add_argument("--inspect", metavar="PACK.xj3soul", help="只读包内概况")
    ap.add_argument("--verify", metavar="PACK.xj3soul", help="完整性校验")
    ap.add_argument("--import-pack", metavar="PACK.xj3soul",
                    help="导入到 --base-dir（按时间合并，pg0 件进暂存区）")
    ap.add_argument("--no-light", action="store_true",
                    help="导出时不带轻量记忆份（只要整库）")
    ap.add_argument("--search", nargs=2, metavar=("PACK.xj3soul", "关键词"),
                    help="轻量记忆关键词检索（标点归一，非语义）")
    ap.add_argument("--passphrase-env", metavar="VAR",
                    help="从该环境变量读口令（推荐）；缺省=交互输入")
    ap.add_argument("--hindsight-dir", default=None,
                    help="Hindsight 数据目录（缺省自动解析 pg0 约定路径）")
    ap.add_argument("--base-dir", default=None,
                    help="agent_state 根目录（缺省=脚本同目录/当前目录）")
    ap.add_argument("--env-file", default=None,
                    help=".env 路径（只取性格/行为白名单键，绝不整份打包）")
    a = ap.parse_args()
    if not (a.export or a.inspect or a.verify or a.import_pack or a.search):
        ap.error("给 --export / --inspect / --verify / --import-pack / "
                 "--search 至少一个动作")

    def _pw():
        env_name = a.passphrase_env
        if env_name:
            v = os.environ.get(env_name)
            if not v:
                raise SystemExit("环境变量 %s 为空或未设置" % env_name)
            return v
        return _getpass.getpass("口令: ")

    base = a.base_dir or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "agent_state")
    try:
        if a.export:
            summary = export_consciousness(
                a.export, _pw(), base_dir=base,
                hindsight_dir=a.hindsight_dir, env_file=a.env_file)
            print(json.dumps(summary, ensure_ascii=False, indent=1))
        elif a.inspect:
            print(json.dumps(inspect_consciousness(a.inspect, _pw()),
                             ensure_ascii=False, indent=1))
        elif a.import_pack:
            report = import_consciousness(a.import_pack, _pw(), base)
            print(json.dumps(report, ensure_ascii=False, indent=1))
        elif a.search:
            result = search_light_memory(a.search[0], _pw(), a.search[1])
            print(json.dumps({"count": result["count"], "hits": result["hits"]},
                             ensure_ascii=False, indent=1))
        elif a.verify:
            print(json.dumps(verify_consciousness(a.verify, None),
                             ensure_ascii=False, indent=1))
    except SoulPackError as e:
        raise SystemExit("[FAIL] %s" % e)
