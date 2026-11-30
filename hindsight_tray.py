#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Hindsight 托盘开关（老板 2026-11-30 拍板：不要黑框，要能看状态、能一键启停）。

做法照抄仓库现有的 tray_icon.py 那套（pystray 优先，Pillow 画图标），
零新增依赖；黑框的根治办法是托盘自己用 subprocess 隐藏拉起 start.bat。

状态灯（每 3 秒探一次 /health）：
  绿 = 服务在跑且健康
  红 = 进程在、但健康检查不过（半死不活）
  灰 = 没在跑

菜单：启动服务 / 停止服务 / 打开健康页 / 退出（退出前先停服）。
优雅停止：托盘拉起时用 CREATE_NEW_PROCESS_GROUP 建独立进程组，停止时
AttachConsole 过去发 CTRL_BREAK，让它自己收尾；8 秒还不走才 terminate。
（追认：Hindsight 没有 shutdown 接口，77 条路由里只有 health，所以这是
Windows 上能做的最接近优雅的路。）

自启：只有这一处（HKCU Run → pythonw hindsight_tray.py）；
旧的计划任务 \HindsightAutoStart_session 必须删掉，不许两条并存。

用法：
    pythonw hindsight_tray.py        # 正常跑（无窗口）
    python hindsight_tray.py --status # 只打印一次状态（不开托盘，供自检）
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time

HEALTH_URL = os.environ.get("XIAOJU3_HINDSIGHT_HEALTH", "http://127.0.0.1:9077/health")
BAT_PATH = os.environ.get("XIAOJU3_HINDSIGHT_BAT", r"F:\Hindsight\start.bat")
EXE_NAME = "hindsight-api"
POLL_SECONDS = 3.0
STOP_GRACE_SECONDS = 8.0

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CTRL_BREAK_EVENT = 1


# ───────────────────────── 状态探测 ─────────────────────────

def health_ok(timeout=2.0):
    """服务健康检查是否通过。"""
    try:
        import requests
        r = requests.get(HEALTH_URL, timeout=timeout)
        return r.status_code == 200 and "healthy" in r.text
    except Exception:
        return False


def process_running():
    """hindsight-api 进程是否在（不管健康）。"""
    try:
        import psutil
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower().startswith(EXE_NAME):
                return True
    except Exception:
        pass
    return False


def detect_status():
    """返回 'green' / 'red' / 'gray'。"""
    ok = health_ok()
    if ok:
        return "green"
    if process_running():
        return "red"
    return "gray"


def find_api_pids():
    pids = []
    try:
        import psutil
        for p in psutil.process_iter(["name", "pid"]):
            if (p.info["name"] or "").lower().startswith(EXE_NAME):
                pids.append(p.info["pid"])
    except Exception:
        pass
    return pids


# ───────────────────────── 启停 ─────────────────────────

_state = {"proc": None}      # 我们自己拉起的进程（有句柄才能优雅停）

# 用户主动点过「停止」→ 留个旗标，开机自启时不再自动拉起（尊重人的意思）
STOP_FLAG = os.environ.get(
    "XIAOJU3_HINDSIGHT_STOP_FLAG",
    os.path.join(os.path.dirname(BAT_PATH), "tray_user_stopped.flag"))


def user_stopped():
    return os.path.exists(STOP_FLAG)


def _set_user_stopped(stopped):
    try:
        if stopped:
            with open(STOP_FLAG, "w", encoding="utf-8") as f:
                f.write(str(int(time.time())))
        elif os.path.exists(STOP_FLAG):
            os.remove(STOP_FLAG)
    except Exception:
        pass


def start_service(wait_seconds=40.0):
    """隐藏窗口拉起 start.bat，等健康。返回 (ok, 人话原因)。

    CREATE_NEW_PROCESS_GROUP：让子进程自成控制台组，停止时才能发 CTRL_BREAK。
    CREATE_NO_WINDOW：不弹黑框（老板要的就是这个）。
    """
    if health_ok():
        return True, "服务已经在跑"
    if process_running():
        return False, "进程在但健康检查不过（先点停止再启动）"
    if not os.path.exists(BAT_PATH):
        return False, "启动脚本不存在：%s" % BAT_PATH
    # stdout/stderr 落日志文件（pythonw 下没有控制台，DEVNULL 会丢掉全部线索）
    log_dir = os.path.join(os.path.dirname(BAT_PATH), "logs")
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        log_dir = os.path.dirname(BAT_PATH)
    log_path = os.path.join(log_dir, "tray_start.log")
    try:
        logf = open(log_path, "ab")
    except Exception:
        logf = subprocess.DEVNULL
    try:
        # 坑（2026-11-30 实抓）：hindsight-api 启动时会打一段含方块字符的
        # banner。输出一旦被重定向到文件（不是控制台），Python 按系统 locale
        # 用 GBK 编码，直接 UnicodeEncodeError 崩在 print(LOGO)，进程 16 秒
        # 就退。必须给子进程显式 UTF-8，否则「隐藏启动」等于「起不来」。
        child_env = os.environ.copy()
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env["PYTHONUTF8"] = "1"
        proc = subprocess.Popen(
            ["cmd", "/c", BAT_PATH],
            creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
            env=child_env, close_fds=True)
    except Exception as e:
        return False, "拉起失败：%s" % e
    finally:
        try:
            if logf is not subprocess.DEVNULL:
                logf.close()
        except Exception:
            pass
    _state["proc"] = proc
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if health_ok():
            return True, "已启动"
        if proc.poll() is not None and not process_running():
            return False, "启动脚本退出了（看 %s）" % log_path
        time.sleep(0.5)
    return False, "等了 %.0f 秒还没健康，先看看日志" % wait_seconds


def _send_ctrl_break(pid):
    """把 CTRL_BREAK 送到目标进程所在的控制台进程组。

    坑（2026-11-30 实测）：GenerateConsoleCtrlEvent(CTRL_BREAK, 0) 会发给
    整个控制台的所有进程，包括刚 AttachConsole 上去的我们自己——测试脚本
    当场被杀、一句输出都没有。必须按进程组号发（CREATE_NEW_PROCESS_GROUP
    起的子进程，组号就是它的 pid），并给自己装一个忽略 CTRL_BREAK 的处理器。
    """
    k32 = ctypes.windll.kernel32
    try:
        # 自己先免疫：处理器返回 True = 已处理，不执行默认的退出行为
        HANDLER = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
        k32.SetConsoleCtrlHandler(HANDLER(lambda _sig: True), True)
    except Exception:
        pass
    try:
        k32.FreeConsole()
    except Exception:
        pass
    try:
        if not k32.AttachConsole(ctypes.c_uint(pid)):
            return False
        ok = bool(k32.GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid))
        k32.FreeConsole()
        return ok
    except Exception:
        try:
            k32.FreeConsole()
        except Exception:
            pass
        return False


def stop_service(grace=STOP_GRACE_SECONDS):
    """优雅停止：先发 CTRL_BREAK，超时才 terminate。返回 (ok, 人话原因)。"""
    if not process_running() and not health_ok():
        _state["proc"] = None
        return True, "本来就没在跑"
    signaled = False
    for pid in find_api_pids():
        if _send_ctrl_break(pid):
            signaled = True
    proc = _state.get("proc")
    if proc is not None:
        try:
            proc.terminate()          # 控制台组信号失败时它也兜一层
        except Exception:
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        if not process_running() and not health_ok():
            _state["proc"] = None
            return True, ("已优雅停止" if signaled else "已停止（信号未送达，走终止）")
        time.sleep(0.5)
    # 超时 → 强杀进程树，并复验
    try:
        import psutil
        for pid in find_api_pids():
            try:
                p = psutil.Process(pid)
                for child in p.children(recursive=True):
                    try:
                        child.kill()
                    except Exception:
                        pass
                p.kill()
            except Exception:
                pass
    except Exception:
        pass
    time.sleep(1.0)
    if not process_running():
        _state["proc"] = None
        return True, "已强制停止（%ds 内没优雅退出）" % grace
    return False, "停止失败：进程还在"


# ───────────────────────── 托盘 ─────────────────────────

def _icon_image(color):
    """画一个彩色圆点当状态灯（32×32，托盘主用尺寸）。"""
    from PIL import Image, ImageDraw
    palette = {"green": (34, 197, 94, 255),
               "red": (239, 68, 68, 255),
               "gray": (156, 163, 175, 255)}
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((3, 3, 29, 29), fill=palette.get(color, palette["gray"]))
    return img


_STATUS_TEXT = {"green": "运行中（健康）", "red": "异常（进程在但健康检查不过）",
                "gray": "已停止"}


def run_tray():
    import pystray

    state = {"status": detect_status()}
    icon_holder = {}

    def refresh():
        st = detect_status()
        if st != state["status"]:
            state["status"] = st
            try:
                icon_holder["icon"].icon = _icon_image(st)
                icon_holder["icon"].title = "Hindsight：%s" % _STATUS_TEXT[st]
                icon_holder["icon"].update_menu()
            except Exception:
                pass

    def monitor():
        while True:
            time.sleep(POLL_SECONDS)
            try:
                refresh()
            except Exception:
                pass

    def on_start(icon, item):
        _set_user_stopped(False)      # 手动启动=解除「我不想要它」的旗标
        ok, msg = start_service()
        print("[tray] 启动：" + msg)
        refresh()

    def on_stop(icon, item):
        _set_user_stopped(True)       # 手动停止=记下来，开机别再自己起来
        ok, msg = stop_service()
        print("[tray] 停止：" + msg)
        refresh()

    def on_health(icon, item):
        import webbrowser
        try:
            webbrowser.open(HEALTH_URL)
        except Exception:
            pass

    def on_quit(icon, item):
        # 老板令：退出即停服，安全关闭
        stop_service()
        icon.stop()

    def status_item_text(item=None):
        return "状态：" + _STATUS_TEXT[state["status"]]

    menu = pystray.Menu(
        pystray.MenuItem(status_item_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("启动服务", on_start),
        pystray.MenuItem("停止服务", on_stop),
        pystray.MenuItem("打开健康页", on_health),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出（并停服）", on_quit),
    )
    icon = pystray.Icon("hindsight", _icon_image(state["status"]),
                        "Hindsight：%s" % _STATUS_TEXT[state["status"]], menu)
    icon_holder["icon"] = icon
    threading.Thread(target=monitor, daemon=True, name="hindsight-status").start()

    def boot():
        """开机自启：服务没跑且用户没主动停过 → 自动拉起（托盘就是唯一自启）。"""
        time.sleep(1.0)
        try:
            if user_stopped():
                print("[tray] 用户上次手动停止过，本次不自动拉起")
                return
            if not health_ok():
                ok, msg = start_service()
                print("[tray] 开机拉起：" + msg)
                refresh()
        except Exception as e:
            print("[tray] 开机拉起异常：%s" % e)

    threading.Thread(target=boot, daemon=True, name="hindsight-boot").start()
    icon.run()


def main():
    if "--status" in sys.argv:
        st = detect_status()
        print(json.dumps({"status": st, "text": _STATUS_TEXT[st],
                          "health": health_ok(), "process": process_running(),
                          "pids": find_api_pids()}, ensure_ascii=False))
        return 0
    try:
        run_tray()
    except Exception as e:
        print("托盘启动失败：%s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
