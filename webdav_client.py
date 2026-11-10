"""webdav_client · 内置 WebDAV 客户端（M6 灵魂包云端落点，2026-11-10）。

老板定稿（机箱原则）：WebDAV 客户端必须内置，绝不许要求用户装 rclone/AList。
本模块只做「灵魂包备份」需要的四件事，不做通用网盘浏览器：

- `enabled()`      配置是否齐全（URL + 账号；密码走 env/凭据库，不入库不入仓）
- `put_atomic()`   先传 `<name>.part` 再 MOVE 改名——**半包绝不落到正式名**
- `get()`          下载整包（失败显式抛，绝不返回残缺 bytes 当成功）
- `exists()`       HEAD 探活

所有方法失败抛 WebDAVError（调用方决定是否降级），成功返回明确值。
不打印、不记录任何凭据与包内容。
"""
from __future__ import annotations

import os
from urllib.parse import quote, urljoin, unquote

import requests

URL_ENV = "XIAOJU3_WEBDAV_URL"
USER_ENV = "XIAOJU3_WEBDAV_USER"
PASS_ENV = "XIAOJU3_WEBDAV_PASS"
TIMEOUT = 30


class WebDAVError(Exception):
    """WebDAV 任何失败显式抛（半包/鉴权/网络），不静默当成功。"""


def _cfg():
    url = str(os.environ.get(URL_ENV, "")).strip()
    user = str(os.environ.get(USER_ENV, "")).strip()
    pwd = str(os.environ.get(PASS_ENV, "")).strip()
    return url, user, pwd


def enabled():
    """URL 与账号齐备才算启用（缺密码=未配置，绝不空密码硬试）。"""
    url, user, pwd = _cfg()
    return bool(url and user and pwd)


def _base(url):
    return url if url.endswith("/") else url + "/"


def _url_for(remote_path):
    """远端路径 → 完整 URL。安全：拒绝穿越（批93 秘书红队 P2）。

    ①绝对路径（盘符/根斜杠/反斜杠）直接拒；②'.'/'..' 段拒；③拼出的
    URL 必须仍以配置 base 为前缀（双保险——quote 后的 %2E%2E 也拦）。"""
    url, _u, _p = _cfg()
    if not url:
        raise WebDAVError("未配置 %s" % URL_ENV)
    rp = str(remote_path or "")
    if rp.startswith("/") or rp.startswith("\\") or (
            len(rp) >= 2 and rp[1] == ":"):
        raise WebDAVError("远端路径不允许绝对路径: %r" % rp[:60])
    segs = [seg for seg in rp.split("/") if seg]
    for seg in segs:
        unq = unquote(seg)
        if unq in (".", "..") or "\\" in unq or (len(unq) >= 2
                                                   and unq[1] == ":"):
            raise WebDAVError("远端路径不允许穿越段: %r" % seg[:60])
    base = _base(url)
    rel = "/".join(quote(seg) for seg in segs)
    full = urljoin(base, rel)
    if not full.startswith(base):
        raise WebDAVError("远端路径逃逸出配置根: %r" % rp[:60])
    return full


def _auth():
    _url, user, pwd = _cfg()
    return (user, pwd)


def _ensure_parent_dir(remote_path, session=None):
    """确保远端父目录存在（MKCOL 逐级创建；405/301=已存在视为成功）。

    [批85 联调实锤] 缺失父目录的 PUT 回 409（RFC4918 同语义）——不自动
    建目录=首包必败。逐级建，已存在不报错，任何 MKCOL 失败只告警不阻断
    （父目录可能由服务端策略管理，最终以上传结果为准）。"""
    from urllib.parse import urljoin, quote
    url, _u, _p = _cfg()
    segs = [seg for seg in remote_path.strip("/").split("/") if seg]
    if len(segs) <= 1:
        return   # 直落根下，无父目录可建
    prefix = _base(url)
    for seg in segs[:-1]:
        prefix = urljoin(prefix, quote(seg) + "/")
        try:
            r = (session or requests).request(
                "MKCOL", prefix, auth=_auth(), timeout=10)
            if r.status_code not in (200, 201, 301, 405):
                print("⚠️ [webdav] MKCOL %s → HTTP %s（继续尝试上传）"
                      % (prefix, r.status_code))
        except Exception as e:
            print("⚠️ [webdav] MKCOL 异常（继续尝试上传）: %s" % e)


def put_atomic(remote_path, data, session=None):
    """原子上传：自动确保远端父目录（批85 联调实锤 409）→ PUT
    `<path>.part` → MOVE 到正式名。返回 remote_path。"""
    if not enabled():
        raise WebDAVError("WebDAV 未配置（%s/%s/%s）"
                          % (URL_ENV, USER_ENV, PASS_ENV))
    _ensure_parent_dir(remote_path, session=session)
    if not isinstance(data, (bytes, bytearray)):
        raise WebDAVError("只接受 bytes")
    s = session or requests
    part = _url_for(remote_path) + ".part"
    final = _url_for(remote_path)
    try:
        r = s.put(part, data=data, auth=_auth(), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise WebDAVError("上传失败（网络）: %s" % type(e).__name__)
    if getattr(r, "status_code", 0) not in (200, 201, 204):
        raise WebDAVError("上传 .part 被拒: HTTP %s" % r.status_code)
    try:
        mv = s.request("MOVE", part, auth=_auth(), timeout=TIMEOUT,
                       headers={"Destination": final, "Overwrite": "T"})
    except requests.RequestException as e:
        raise WebDAVError("改名失败（网络）: %s" % type(e).__name__)
    if getattr(mv, "status_code", 0) not in (200, 201, 204):
        raise WebDAVError("MOVE 改名为正式包失败: HTTP %s" % mv.status_code)
    return remote_path


def get(remote_path, session=None):
    """下载整包 bytes；HTTP 非 2xx 一律抛（不返回残缺内容）。"""
    s = session or requests
    try:
        r = s.get(_url_for(remote_path), auth=_auth(), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise WebDAVError("下载失败（网络）: %s" % type(e).__name__)
    if getattr(r, "status_code", 0) != 200:
        raise WebDAVError("下载失败: HTTP %s" % r.status_code)
    return r.content


def exists(remote_path, session=None):
    s = session or requests
    try:
        r = s.head(_url_for(remote_path), auth=_auth(), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise WebDAVError("探活失败（网络）: %s" % type(e).__name__)
    return getattr(r, "status_code", 0) in (200, 204)


def backup_soul_pack(pack_path, remote_path=None, session=None):
    """把一个本地灵魂包上传到 WebDAV（默认同名）。返回远端路径。"""
    if not os.path.isfile(pack_path):
        raise WebDAVError("灵魂包不存在: %s" % pack_path)
    with open(pack_path, "rb") as f:
        data = f.read()
    return put_atomic(remote_path or os.path.basename(pack_path), data,
                      session=session)
