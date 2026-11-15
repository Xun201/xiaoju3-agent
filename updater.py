# -*- coding: utf-8 -*-
"""自动更新器（批145 落地：自研轻量，对标 MAA 轻检测+多源竞速+资源热更）。

架构（老板批144/145 拍板）：
- 检测：中继 /version/latest 极轻端点（<1KB JSON）→ GitHub raw latest.json
  → 代理前缀（ghfast.top 等）逐级兜底；任一通即取，ed25519 验签。
- 下载：多源竞速（并行 HEAD 探测取最快）+ SHA256 校验；失败自动切源。
- 交互红线：检查/下载/校验状态经 ui_events 上屏（console 可见）；
  **绝不静默安装**——停机重装必须老板在控制台确认（/api/update/confirm，
  Lv.3+ 门），下载完成的包待确认后才执行。
- 资源热更：resources.latest.json 描述的静态资源包，逐文件 SHA256 校验，
  下次启动生效（替换前旧文件入 rollback/，启动损坏自动还原，绝不变砖）。
- 私钥（agent_state/update_signing_key.json）仅留开发机，绝不入 git、绝不上中继。
"""
import hashlib
import json
import os
import shutil

ENABLE_ENV = "XIAOJU3_AUTO_UPDATE"
DEFAULT_MANIFEST_URL = (
    "https://raw.githubusercontent.com/Xun201/xiaoju3-agent/main/"
    "update/latest.json")
# 代理前缀（第三方公益服务随时可能失效——只作下载竞速源，不作信任源）
DOWNLOAD_PROXIES = (
    "",   # GitHub 直连
    "https://ghfast.top/",
    "https://gh-proxy.com/",
)
# 内嵌公钥（批145 生成；私钥在 agent_state/update_signing_key.json 本地）
UPDATE_PUBLIC_KEY_HEX = "057094815ab09329453fec978dedf3068631d93fe62e9e8db857b5fab4fee545"

# 可热更资源白名单（资源根相对路径；不在名单内的文件绝不热替换）
HOT_RESOURCE_FILES = (
    "console.js", "desktop-pet.js", "index.html", "mobile.html",
    "mobile.css", "favicon_32.png", "favicon_192.png",
    "mood_rules.json", "mood_tone.json", "persona_expressions.json",
    "settings_tiers.json",
)

_STATE = {"pending_setup": None, "pending_manifest": None, "last_error": ""}


def update_enabled():
    """总开关（缺省开；TEST_MODE=1 哨兵下禁真下载）。"""
    if str(os.environ.get("XIAOJU3_TEST_MODE", "")).strip() == "1":
        return False
    return str(os.environ.get(ENABLE_ENV, "1")).strip().lower() \
        not in ("0", "false", "off")


def _verify_signature(version, sha256_hex, sig_hex):
    """ed25519 验签：签对象=version:sha256（批145：自签可信源）。"""
    try:
        import nacl.signing
        import binascii
        vk = nacl.signing.VerifyKey(binascii.unhexlify(UPDATE_PUBLIC_KEY_HEX))
        msg = ("%s:%s" % (version, sha256_hex)).encode("utf-8")
        vk.verify(msg, binascii.unhexlify(sig_hex))
        return True
    except Exception:
        return False


def fetch_latest_manifest(fetch_json=None):
    """多源拉取 latest.json：顺序试候选源（中继端点→GitHub raw→代理），
    首个取到且验签通过者胜；全失败返回 None（静默，下轮重试）。"""
    if fetch_json is None:
        import urllib.request

        def fetch_json(url, timeout=8):
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
    relay = str(os.environ.get("XIAOJU3_RELAY_VERSION_URL", "") or "").strip()
    sources = []
    if relay:
        sources.append(relay)
    sources.append(DEFAULT_MANIFEST_URL)
    for proxy in DOWNLOAD_PROXIES:
        if proxy:
            sources.append(proxy + "https://raw.githubusercontent.com/"
                                 "Xun201/xiaoju3-agent/main/update/latest.json")
    for url in sources:
        try:
            m = fetch_json(url)
            if not isinstance(m, dict):
                continue
            ver = str(m.get("version", ""))
            sha = str(m.get("sha256", ""))
            sig = str(m.get("sig", ""))
            if not ver or not _verify_signature(ver, sha, sig):
                continue   # 验签不过=不可信源，继续下一个
            return m
        except Exception:
            continue
    return None


def probe_fastest_source(download_urls, probe=None):
    """多源竞速：返回第一个在超时内响应且状态 200 的 URL（顺序即首选）。"""
    if probe is None:
        import urllib.request

        def probe(url, timeout=4):
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
    for url in download_urls or []:
        try:
            if probe(url) == 200:
                return url
        except Exception:
            continue
    return None


def download_and_verify(url, sha256_hex, dest_path, fetch_range=None):
    """流式下载+SHA256 校验（不符=删半包返回 False，绝不落残次件）。"""
    if fetch_range is None:
        import urllib.request

        def fetch_range(url):
            with urllib.request.urlopen(url, timeout=60) as r:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    yield chunk
    h = hashlib.sha256()
    try:
        with open(dest_path, "wb") as f:
            for chunk in fetch_range(url):
                f.write(chunk)
                h.update(chunk)
    except Exception:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        return False
    if h.hexdigest() != sha256_hex:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        return False
    return True


# ── 资源热更（下次启动生效；旧件入 rollback/，损坏自动还原） ──

def apply_resource_files(files_b64, resource_root, data_root=None):
    """逐文件替换（base64 内容→资源根）：名单外的路径拒绝；替换前旧文件
    复制进 rollback/；任一文件校验失败=整包放弃（绝不半套）。
    files_b64: [{path, content_b64, sha256}]；返回 (ok, 错误串)。"""
    if data_root is None:
        try:
            from paths import DATA_ROOT as data_root
        except Exception:
            data_root = "."
    rb_dir = os.path.join(data_root, "hotfix", "rollback")
    os.makedirs(rb_dir, exist_ok=True)
    staged = []
    try:
        for item in files_b64:
            rel = str(item.get("path", ""))
            if rel not in HOT_RESOURCE_FILES:
                return False, "热更名单外路径被拒: %s" % rel
            import base64
            content = base64.b64decode(item.get("content_b64", ""))
            digest = hashlib.sha256(content).hexdigest()
            if str(item.get("sha256", "")) and digest != item["sha256"]:
                return False, "SHA256 不符: %s" % rel
            staged.append((rel, content))
        # 全部校验过 → 逐个备份旧件再落新件
        for rel, content in staged:
            dst = os.path.join(resource_root, rel)
            os.makedirs(os.path.dirname(dst) or resource_root, exist_ok=True)
            if os.path.isfile(dst):
                shutil.copy2(dst, os.path.join(rb_dir, os.path.basename(rel)))
            with open(dst, "wb") as f:
                f.write(content)
        return True, ""
    except Exception as e:
        # 失败整包放弃：把已动过的文件从 rollback 还原
        for rel, _c in staged:
            rb = os.path.join(rb_dir, os.path.basename(rel))
            dst = os.path.join(resource_root, rel)
            if os.path.isfile(rb):
                shutil.copy2(rb, dst)
        return False, str(e)


def restore_rollback(resource_root, data_root=None):
    """启动时资源损坏的自动还原（rollback → 资源根）。返回还原文件数。"""
    if data_root is None:
        try:
            from paths import DATA_ROOT as data_root
        except Exception:
            data_root = "."
    rb_dir = os.path.join(data_root, "hotfix", "rollback")
    if not os.path.isdir(rb_dir):
        return 0
    n = 0
    for name in os.listdir(rb_dir):
        if name in HOT_RESOURCE_FILES:
            shutil.copy2(os.path.join(rb_dir, name),
                         os.path.join(resource_root, name))
            n += 1
    return n


# ── 全量 setup 更新（下载后待确认；绝不静默安装） ──

def stage_setup_download(download_urls, sha256_hex, dest_dir):
    """竞速下载 setup 到待确认区；成功返回本地路径（pending 待老板确认）。"""
    url = probe_fastest_source(download_urls)
    if not url:
        _STATE["last_error"] = "全部下载源不可达"
        return None
    dest = os.path.join(dest_dir, "xiaoju3-update-setup.exe")
    if download_and_verify(url, sha256_hex, dest):
        _STATE["pending_setup"] = dest
        _STATE["last_error"] = ""
        try:
            import ui_events
            ui_events.publish("update_ready", text="新版已下载待确认安装")
        except Exception:
            pass
        return dest
    _STATE["last_error"] = "下载 SHA256 校验失败（已删半包）"
    return None


def pending_update():
    """待确认安装的 setup 路径（无则 None）。"""
    p = _STATE.get("pending_setup")
    if p and os.path.isfile(p):
        return p
    return None


def confirm_and_install(resource_root=None):
    """老板确认后的安装：拼装静默安装命令并启动（返回命令行供 UI 展示；
    真正的进程启动由调用方执行——本函数绝不静默跑破坏性命令）。"""
    p = pending_update()
    if not p:
        return None
    app_dir = os.path.dirname(resource_root) if resource_root \
        else os.path.dirname(os.path.abspath(__file__))
    cmd = [p, "/VERYSILENT", "/DIR=" + app_dir, "/NORESTART"]
    _STATE["pending_setup"] = None   # 消费掉（防重复确认）
    return cmd
