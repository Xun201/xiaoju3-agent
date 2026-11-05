# -*- coding: utf-8 -*-
"""P1 HTTPS 证书监控（2026-11-05 老板批复，产品化加固批）。

盲区报告 P1-3：中继证书到期=全链路断（手机/香橙派全失联），无预警。
当前实况（PoC 实测）：自签十年期（2036 到期），暂无近忧——但监控
必须有（换 Let's Encrypt 后 90 天周期，忘续即断）。

机制：心跳周期顺带探测（节流 6 小时一轮）：
- TLS 握手读对端证书 notAfter → 剩余天数；
- <14 天 → 每次心跳打告警行；<7 天 → 告警+落 agent_state/cert_alert.json
  （dashboard 可读，设备全景卡后续可消费）；
- 探测失败（中继不在线）静默跳过（看门狗 deps_watchdog 管在线态）。
纯 stdlib（ssl+socket），零新依赖；异常绝不抛出（监控不拖垮心跳）。
"""

import json
import os
import socket
import ssl
import tempfile
import time
from datetime import datetime, timezone

_RELAY_HOST = os.environ.get("XIAOJU3_RELAY_HOST", "198.18.6.73")
_RELAY_PORT = int(os.environ.get("XIAOJU3_RELAY_PORT", "8443"))
_PROBE_INTERVAL = 6 * 3600        # 6 小时一轮
_WARN_DAYS = 14
_CRITICAL_DAYS = 7
_ALERT_FILE = os.path.join("agent_state", "cert_alert.json")

_state = {"next_probe": 0.0}


def get_cert_expiry(host=None, port=None, timeout=8):
    """TLS 握手读证书到期日。返回 (datetime|None, err|None)。"""
    host = host or _RELAY_HOST
    port = port or _RELAY_PORT
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                der = ssock.getpeercert(binary_form=True)
        pem = ssl.DER_cert_to_PEM_cert(der)
        p = os.path.join(tempfile.mkdtemp(), "probe.pem")
        with open(p, "w") as f:
            f.write(pem)
        info = ssl._ssl._test_decode_cert(p)
        na = info.get("notAfter") or ""
        for fmt in ("%b %d %H:%M:%S %Y %Z", "%b %d %H:%M:%S %Y GMT"):
            try:
                return datetime.strptime(na, fmt).replace(tzinfo=timezone.utc), None
            except ValueError:
                continue
        return None, "notAfter 解析失败: %r" % na
    except Exception as e:
        return None, str(e)[:100]


def cert_days_left(host=None, port=None):
    """剩余天数（int）。失败返回 (None, err)。"""
    exp, err = get_cert_expiry(host, port)
    if exp is None:
        return None, err
    return (exp - datetime.now(timezone.utc)).days, None


def heartbeat_tick(now=None):
    """心跳挂载点（节流 6h）。返回告警串（临期时）或 None。

    - >=14 天：静默（返回 None，不落盘）；
    - <14 天：打告警行+落 cert_alert.json（dashboard 消费）；
    - 探测失败：静默 None（在线态归看门狗管）。
    """
    now = now or time.time()
    if now < _state["next_probe"]:
        return None
    _state["next_probe"] = now + _PROBE_INTERVAL
    days, err = cert_days_left()
    if days is None:
        return None   # 中继不在线/握手失败——看门狗管
    if days >= _WARN_DAYS:
        try:   # 健康态顺手清历史告警文件
            if os.path.isfile(_ALERT_FILE):
                os.remove(_ALERT_FILE)
        except OSError:
            pass
        return None
    level = "🔴 紧急" if days < _CRITICAL_DAYS else "🟡 预警"
    msg = (f"{level}：中继证书仅剩 {days} 天（{_RELAY_HOST}:{_RELAY_PORT}）"
           f"——到期手机/香橙派全断联，请尽快续签！")
    try:
        os.makedirs(os.path.dirname(_ALERT_FILE) or ".", exist_ok=True)
        with open(_ALERT_FILE, "w", encoding="utf-8") as f:
            json.dump({"days_left": days, "host": _RELAY_HOST,
                       "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "level": "critical" if days < _CRITICAL_DAYS else "warn"},
                      f, ensure_ascii=False)
    except OSError:
        pass
    return msg


def get_status():
    """读当前告警态（不触发探测）——dashboard 轻读。"""
    try:
        with open(_ALERT_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


if __name__ == "__main__":
    d, e = cert_days_left()
    print("证书剩余:", d, "天" if d is not None else e)
