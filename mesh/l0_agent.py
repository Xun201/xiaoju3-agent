#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L0 agent（M1 脊柱期）——香橙派 3B 设备代理。

部署到香橙派后常驻运行，完成三件事：
  1. 注册：POST /api/mesh/register（caps 能力键 + res 资源余量 + TTL）
  2. 心跳：每 30s POST /api/l0/heartbeat（带 caps_hash 指纹——
     与注册表一致时只续 last_seen 省流；PC 回 full_sync=True 时
     下轮心跳自动重注册全量）
  3. 断网缓冲退避：连不上 PC 时指数退避（30s→60s→120s 上限 300s），
     恢复后立即重试

用法（香橙派上）：
  python3 l0_agent.py --pc http://198.18.0.x:5003 --device orangepi-3b
  # 建议配合 systemd：见 docs/DEPLOY_ARM64.md

依赖：仅 Python 3 标准库（urllib）——香橙派零 pip 依赖开箱即用。
"""
import argparse
import json
import os
import time
import urllib.error
import urllib.request

# 本机能力声明（大当家拍板的 6 键白名单内自选）
CAPS = ["sensor.poll", "timer.cron", "notify.push", "io.gpio"]


# ── 断网缓冲（M3 批41）：SQLite 本地任务队列 ──
# 造物主硬件安全红线：上限 1000 条（防写满开发板存储）；轻量单表。
_OFFLINE_DB = os.path.expanduser("~/.xj3_l0_offline.db")
_OFFLINE_CAP = 1000


def _offline_init():
    """初始化断网缓冲表（不存在则建；损坏则重建——缓冲可牺牲）。"""
    import sqlite3
    try:
        db = sqlite3.connect(_OFFLINE_DB)
        db.execute("CREATE TABLE IF NOT EXISTS buf ("
                   "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                   "task_id TEXT UNIQUE, cap TEXT, payload TEXT, "
                   "deadline_s INTEGER, enqueued_at REAL)")
        db.commit()
        return db
    except Exception:
        try:
            os.remove(_OFFLINE_DB)
            db = sqlite3.connect(_OFFLINE_DB)
            db.execute("CREATE TABLE buf ("
                       "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                       "task_id TEXT UNIQUE, cap TEXT, payload TEXT, "
                       "deadline_s INTEGER, enqueued_at REAL)")
            db.commit()
            return db
        except Exception:
            return None


def offline_enqueue(task):
    """任务入断网缓冲（PC 不可达时任务不丢；满 1000 弃最旧）。"""
    import sqlite3, json as _json
    db = _offline_init()
    if not db:
        return False
    try:
        n = db.execute("SELECT COUNT(*) FROM buf").fetchone()[0]
        if n >= _OFFLINE_CAP:
            db.execute("DELETE FROM buf WHERE id=(SELECT MIN(id) FROM buf)")
        db.execute("INSERT OR REPLACE INTO buf "
                   "(task_id, cap, payload, deadline_s, enqueued_at) "
                   "VALUES (?,?,?,?,?)",
                   (task.get("task_id"), task.get("cap"),
                    _json.dumps(task.get("payload") or {}),
                    int(task.get("deadline_s") or 300), time.time()))
        db.commit()
        return True
    except Exception:
        return False
    finally:
        db.close()


def offline_drain(pc, device):
    """恢复在线后按序补执行缓冲任务（时间戳保真）。"""
    import sqlite3, json as _json
    db = _offline_init()
    if not db:
        return 0
    rows = db.execute("SELECT task_id, cap, payload, deadline_s "
                      "FROM buf ORDER BY id ASC").fetchall()
    done = 0
    for tid, cap, payload_json, deadline_s in rows:
        try:
            payload = _json.loads(payload_json or "{}")
            ok, result = execute_task({"cap": cap, "payload": payload,
                                       "deadline_s": deadline_s})
            report_task(pc, device, tid, ok, result)
            done += 1
        except Exception:
            break   # PC 又不可达——剩余留缓冲下轮再补
        db.execute("DELETE FROM buf WHERE task_id=?", (tid,))
        db.commit()
    db.close()
    return done


_AUTH_CODE = ""   # 模块级（main 设置）——LAN 访问码（生产 dashboard 的
# P0-1 鉴权门：非回环请求须带 X-Auth 头，否则 401）


def _post(pc, path, payload, timeout=8):
    headers = {"Content-Type": "application/json"}
    if _AUTH_CODE:
        headers["X-Auth"] = _AUTH_CODE
    req = urllib.request.Request(
        pc.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _read_res():
    """本机资源余量（尽力而为——读不到就报空，注册表容忍缺键）。"""
    res = {}
    try:
        with open("/proc/loadavg") as f:
            res["load1"] = float(f.read().split()[0])
    except Exception:
        pass
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    res["mem_free_mb"] = int(line.split()[1]) // 1024
                    break
    except Exception:
        pass
    try:
        st = os_statvfs("/")
        res["disk_free_mb"] = st.f_bavail * st.f_frsize // (1024 * 1024)
    except Exception:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            res["cpu_temp_c"] = round(int(f.read().strip()) / 1000.0, 1)
    except Exception:
        pass
    return res


def os_statvfs(path):
    import os
    return os.statvfs(path)


def net_ok():
    """外网连通探测（心跳 net_ok 位——PC 侧判断 Pi 是否断外网）。"""
    try:
        urllib.request.urlopen("http://connect.rom.miui.com/generate_204",
                                timeout=4)
        return True
    except Exception:
        return False


def _lan_ip():
    """本机 LAN IP（注册 meta 用——PC 反向探活直连它）。"""
    import socket as _sock
    try:
        s = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
        s.connect(("198.18.31.0", 1))   # 假连网关（不发包）
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return ""


def register_full(pc, device, args):
    payload = {
        "device": device,
        "caps": CAPS,
        "res": _read_res(),
        "ttl": 86400,
        "autonomy": "local_automaton",   # 大当家边界：本地自动机
        "level": "L0",
        "meta": {"hostname": device, "agent": "l0_agent.py M1",
             "lan_ip": _lan_ip(), "probe_port": 9701},
    }
    resp = _post(pc, "/api/mesh/register", payload)
    if resp.get("code") == 200:
        data = resp.get("data") or {}
        rejected = data.get("rejected_caps") or []
        if rejected:
            print(f"[warn] 以下能力键被 PC 拒绝（不在白名单）: {rejected}")
        return data.get("caps_hash")
    raise RuntimeError(f"注册失败: {resp}")


def heartbeat(pc, device, caps_hash_v):
    payload = {
        "device": device,
        "net_ok": net_ok(),
        "level": "L0",
        "caps": CAPS,
        "caps_hash": caps_hash_v,
        "res": _read_res(),
    }
    resp = _post(pc, "/api/l0/heartbeat", payload)
    return resp


def execute_task(task):
    """本地执行受派任务（M2 执行器）。

    支持 cap：
      - notify.push：推送提醒（M2 版打印+日志；接 iOS/Android 推送归
        M3 容错期后的通道接入）
      - timer.cron：本地到点触发（payload.cron_ts 到时推送——本版
        由 PC 端算好触发时刻，L0 只负责到点执行，保持"本地自动机"边界）
      - io.gpio：GPIO 操作（payload.pin/level——需 root，香橙派实机才生效）
    返回 (ok, result_dict)。"""
    cap = task.get("cap")
    payload = task.get("payload") or {}
    try:
        if cap == "sensor.poll":
            # [批49++ 2026-11-07] 自报 CAPS 含 sensor.poll 但执行体曾缺席——
            # 收到即 unsupported cap → 报失败 → 死信（9 条死信事故根因）。
            # 补实现：读板载传感器状态（温度/负载/内存）返回真实数据。
            import time as _t, os as _os
            def _read(path, default=None):
                try:
                    return open(path).read().strip()
                except Exception:
                    return default
            temps = []
            try:
                for z in sorted(_os.listdir('/sys/class/thermal'))[:4]:
                    if z.startswith('thermal_zone'):
                        v = _read(f'/sys/class/thermal/{z}/temp')
                        if v and v.isdigit():
                            temps.append(round(int(v) / 1000.0, 1))
            except Exception:
                pass
            load1 = 0.0
            try:
                loads = open('/proc/loadavg').read().split()
                load1 = round(float(loads[0]), 2)
            except Exception:
                pass
            mem = {}
            try:
                for line in open('/proc/meminfo'):
                    k = line.split(':')[0]
                    v = line.split()[1]
                    if k in ('MemTotal', 'MemAvailable'):
                        mem[k] = round(int(v) / 1024.0)
            except Exception:
                pass
            return True, {
                'sensor': 'orangepi-3b onboard',
                'temps_c': temps,
                'load1': load1,
                'mem_total_mb': mem.get('MemTotal'),
                'mem_available_mb': mem.get('MemAvailable'),
                'ts': int(_t.time()),
                'note': str(payload.get('note') or ''),
            }
        if cap == "notify.push":
            text = payload.get("text") or "(空提醒)"
            print(f"[🔔 推送] {text}")
            return True, {"pushed": text}
        if cap == "timer.cron":
            # payload.cron_ts（epoch 秒）到点前自旋等待（最长等 deadline）
            import time as _t
            target = int(payload.get("cron_ts") or 0)
            text = payload.get("text") or "(定时提醒)"
            if target > _t.time():
                wait = target - _t.time()
                print(f"[⏰ 定时] {wait:.0f}s 后触发：{text}")
                _t.sleep(max(0, min(wait, task.get("deadline_s", 300))))
            print(f"[🔔 到点推送] {text}")
            return True, {"fired_at": int(_t.time()), "text": text}
        if cap == "io.gpio":
            pin = payload.get("pin")
            level = payload.get("level")
            try:
                with open(f"/sys/class/gpio/export", "w") as f:
                    f.write(str(pin))
                with open(f"/sys/class/gpio/gpio{pin}/direction", "w") as f:
                    f.write("out")
                with open(f"/sys/class/gpio/gpio{pin}/value", "w") as f:
                    f.write("1" if level else "0")
                return True, {"pin": pin, "level": level}
            except Exception as ge:
                # 非 root/无 GPIO（如 mock 环境）——记录但不报失败
                # （任务语义已尽：PC 知道设备尽力了）
                return True, {"pin": pin, "simulated": True,
                              "note": f"gpio 不可用: {ge}"}
        # 未知 cap：拒收（ok=False 让 PC 重派/死信——不装懂）
        return False, {"error": f"unsupported cap: {cap}"}
    except Exception as e:
        return False, {"error": str(e)}


def report_task(pc, device, task_id, ok, result):
    return _post(pc, "/api/mesh/task/report", {
        "task_id": task_id, "device": device, "ok": ok,
        "result": result or {}})


def _execute_and_report(args, task):
    """批61 并发化辅助：单任务 执行→回报（独立线程跑，堵不死心跳）。"""
    try:
        ok, result = execute_task(task)
        try:
            rr = report_task(args.pc, args.device,
                             task["task_id"], ok, result)
            print(f"[L0] 回报 {'✓' if ok else '✗'} → {rr.get('msg')}")
        except Exception as re_:
            print(f"[L0] 回报失败（{re_}）——下轮心跳重取重报")
    except Exception as te:
        print(f"[L0] 任务 {task.get('task_id')} 执行异常：{te}")


def _probe_listener(port=9701):
    """反向探活监听（M3）：PC 直连本端口测可达性——accept 即关，零逻辑。"""
    import socket as _sock
    try:
        srv = _sock.socket()
        srv.setsockopt(_sock.SOL_SOCKET, _sock.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", port))
        srv.listen(2)
        while True:
            try:
                conn, _ = srv.accept()
                conn.close()
            except Exception:
                time.sleep(1)
    except Exception:
        pass   # 端口被占/无权限——探活缺席不碍主链


def main():
    ap = argparse.ArgumentParser(description="小橘3号 L0 设备代理（M1）")
    ap.add_argument("--pc", required=True, help="PC 主控地址 http://ip:5003")
    ap.add_argument("--device", default="orangepi-3b", help="设备名")
    ap.add_argument("--interval", type=int, default=30, help="心跳间隔秒")
    ap.add_argument("--auth", default="", help="LAN 访问码（X-Auth 头，"
                    "生产 dashboard 鉴权用；回环/测试态留空）")
    args = ap.parse_args()
    global _AUTH_CODE
    _AUTH_CODE = args.auth

    fp = None
    backoff = args.interval
    print(f"[L0] 启动：pc={args.pc} device={args.device} "
          f"caps={CAPS} autonomy=local_automaton")
    import threading as _th
    _th.Thread(target=_probe_listener, daemon=True).start()
    while True:
        try:
            if fp is None:
                fp = register_full(args.pc, args.device, args)
                print(f"[L0] 注册成功 caps_hash={fp}")
                backoff = args.interval
            resp = heartbeat(args.pc, args.device, fp)
            if resp.get("code") == 404:
                print("[L0] PC 说未注册（可能重启过）→ 重新注册")
                fp = None
                continue
            if resp.get("full_sync"):
                print("[L0] PC 要求全量同步（能力指纹变化）→ 下轮重注册")
                fp = None
                continue
            # [M2] 心跳响应携带受派任务 → 执行 → 回报
            # [批61 并发化] 每任务独立线程——timer.cron 到点前自旋等待
            # （sleep 最长 deadline 秒），串行执行会堵死心跳循环（不心跳
            # 不取新任务），一条 10 分钟提醒能把后续 sensor.poll 饿死
            # 5 分钟（真机实锤：老板「一次发问出结果」被此坑拖死）。
            # 并发后 timer 自旋只占自己的线程；心跳/取件/快任务照常。
            for task in (resp.get("pending_tasks") or []):
                print(f"[L0] 收到任务 {task.get('task_id')} "
                      f"cap={task.get('cap')}")
                _th.Thread(target=_execute_and_report,
                           args=(args, task), daemon=True).start()
            print(f"[L0] 心跳 OK")
            backoff = args.interval
        except (urllib.error.URLError, ConnectionError, OSError,
                RuntimeError) as e:
            print(f"[L0] 连不上 PC（{type(e).__name__}）——{backoff}s 后重试"
                  f"（断网缓冲退避）")
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)   # 指数退避上限 5 分钟
            # [M3] 恢复在线后先补执行断网缓冲（按序，时间戳保真）
            try:
                drained = offline_drain(args.pc, args.device)
                if drained:
                    print(f"[L0] 断网缓冲补执行 {drained} 条任务")
            except Exception:
                pass
            continue
        time.sleep(args.interval)



if __name__ == "__main__":
    main()
