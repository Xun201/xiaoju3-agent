# -*- coding: utf-8 -*-
"""LAN 发现应答器（批165）——纯 stdlib，零新依赖。

香橙派哨兵等局域网节点发 UDP 广播探针 `XIAOJU_DISCOVER` 到 50035 端口，
本应答器回一份极小 JSON（本机 IP/port/version）给探针来源地址——
广播只含寻址信息，无业务数据（安全约束：最基础寻址信息）。

设计来源：_dev/relay/discovery.py 的 UDP 暗桩轨（批 RS1 已验证的同款
「探针-应答」模式），此处按主线程内嵌常驻线程落地。
零云端、零按量扣费（批147 红线内：纯局域网 UDP）。
"""
import json
import os
import socket
import threading
import time

DISCOVER_PORT = 50035
PROBE_PREFIX = "XIAOJU_DISCOVER"


def _reply_ip(sender_addr):
    """用一条临时 UDP connect 到发送方，让 OS 选出同网段的源 IP——
    多网卡环境不猜网卡，永远回「探针能到达的那个 IP」。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((sender_addr[0], sender_addr[1] or 9))
        return s.getsockname()[0]
    except Exception:
        return ""
    finally:
        s.close()


def start_discovery_responder(get_info=None, port=DISCOVER_PORT,
                              stop_event=None):
    """启动常驻应答线程（daemon）。get_info() 返回附加信息 dict
    （如 {"port": 5003, "version": "2.5.3.27"}），缺省空。
    同 IP 应答限速 1 次/秒（防风暴）。返回线程对象（便于测试 join）。"""

    def _loop():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("", port))
        except Exception as e:
            print("[discovery] bind %d 失败: %s（应答器不启用）" % (port, e),
                  flush=True)
            return
        last_reply = {}
        while True:
            if stop_event is not None and stop_event.is_set():
                sock.close()
                return
            try:
                data, addr = sock.recvfrom(256)
            except OSError:
                continue
            text = data.decode("utf-8", "replace").strip()
            if not text.startswith(PROBE_PREFIX):
                continue
            now = time.time()
            if now - last_reply.get(addr[0], 0) < 1.0:
                continue
            last_reply[addr[0]] = now
            info = {"ip": _reply_ip(addr), "discover_port": port}
            if get_info is not None:
                try:
                    info.update(get_info() or {})
                except Exception:
                    pass
            try:
                sock.sendto(json.dumps(info).encode("utf-8"), addr)
            except Exception:
                continue

    t = threading.Thread(target=_loop, name="xj3-discovery-responder",
                         daemon=True)
    t.start()
    return t


def discovery_enabled():
    """env 开关（批156 面板开关同款口径）：XIAOJU3_DISCOVERY_ENABLED=0 关。"""
    return str(os.environ.get("XIAOJU3_DISCOVERY_ENABLED", "1")).strip().lower() \
        not in ("0", "false", "off", "no")
