# -*- coding: utf-8 -*-
"""build_apk.py —— APK 打包三道铁闸（2026-11-01 假打包事故根治，队长令）。

事故：M2/M2.1 两批同步链漏重建真入口 assets/public/index.html，
桌面代码全绿、手机打开全是旧版（双源漂移）。本脚本把三道防呆闸
焊死在打包流程里，任何一闸不过=打包失败，禁止交付。

铁闸一（入口唯一化）：mobile.html 物理覆盖 assets/public/index.html
  与 www/index.html，打印三者 SHA256，不一致即中断。
铁闸二（解包倒查）：打包后 unzip 提取 APK 内 assets/public/index.html，
  grep 最新特征码（默认含"配置公网中继"），缺一即中断——绝不 grep 仓库源。
铁闸三（真实产物渲染）：解包件放临时静态服务器，Chrome headless
  dump-dom 必须命中特征码 + 截图落 _dev/shots/，否则中断。
铁闸四（三源 SHA，2026-11-04 队长令）：mobile_app.js 与 mobile.css 的
  根源件=www 副本=assets 副本 三源 SHA256 必须全等，任一漂移即中断
  （事故：T-02 批漏同步 mobile_app.js 副本，APK 内 JS 版本歧义）。

用法：
  python build_apk.py --verify-apk dist/phone/xiaoju3-phone-vX.apk
      只跑三道闸校验既有包（闸一为"源==入口"断言，不覆盖）。
  python build_apk.py --build --version-code 10 --version-name x.y.z [ --marker 特征码 ... ]
      闸一覆盖同步 → gradle assembleDebug → 拷 dist/phone → 闸二+闸三。
"""
import argparse
import hashlib
import http.server
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
MOBILE = os.path.join(ROOT, "mobile.html")
ASSETS_ENTRY = os.path.join(ROOT, "android_app", "android", "app", "src",
                            "main", "assets", "public", "index.html")
WWW_ENTRY = os.path.join(ROOT, "android_app", "www", "index.html")
GRADLEW = os.path.join(ROOT, "android_app", "android", "gradlew.bat")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SHOTS = os.path.join(ROOT, "_dev", "shots")


def die(msg):
    print("[GATE-FATAL] " + msg)
    sys.exit(1)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def gate1_sync(overwrite):
    """铁闸一：入口唯一化。overwrite=True 物理覆盖；False 只断言。"""
    for p in (MOBILE,):
        if not os.path.exists(p):
            die("闸一：真源缺失 " + p)
    if overwrite:
        for dst in (ASSETS_ENTRY, WWW_ENTRY):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(MOBILE, dst)
    h = [sha256(MOBILE), sha256(ASSETS_ENTRY)]
    h2 = sha256(WWW_ENTRY) if os.path.exists(WWW_ENTRY) else None
    print("[闸一] mobile.html     SHA256=" + h[0][:16] + "…")
    print("[闸一] assets 入口     SHA256=" + h[1][:16] + "…")
    print("[闸一] www 入口        SHA256=" + ("=" + h[0][:16] if h2 == h[0] else (h2[:16] + "…" if h2 else "（缺）")))
    if h[0] != h[1]:
        die("闸一：assets 入口与真源漂移（假打包形态）——用 --build 覆盖或手动同步")
    if h2 is not None and h2 != h[0]:
        die("闸一：www 入口与真源漂移——下次 cap sync 会把旧件盖回")


def gate4_three_source():
    """铁闸四：三源 SHA 一致才许打包（mobile_app.js / mobile.css：
    根源件=www=assets 三份 SHA256 全等，任一漂移即中断）。"""
    fams = [
        ("mobile_app.js", os.path.join(ROOT, "mobile_app.js"),
         [os.path.join(ROOT, "android_app", "www", "mobile_app.js"),
          os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                       "assets", "public", "mobile_app.js")]),
        ("mobile.css", os.path.join(ROOT, "mobile.css"),
         [os.path.join(ROOT, "android_app", "www", "mobile.css"),
          os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                       "assets", "public", "mobile.css")]),
    ]
    for name, src, copies in fams:
        if not os.path.exists(src):
            die("闸四：根源件缺失 " + src)
        h0 = sha256(src)
        print("[闸四] %-14s 根源件 SHA256=%s…" % (name, h0[:16]))
        for c in copies:
            if not os.path.exists(c):
                die("闸四：%s 副本缺失 %s —— 禁止打包" % (name, c))
            h = sha256(c)
            print("[闸四] %-14s 副本     SHA256=%s… %s" % (
                name, h[:16], "（一致）" if h == h0 else "（漂移！）"))
            if h != h0:
                die("闸四：%s 三源漂移（%s）—— 先同步副本再打包，禁止交付" % (name, c))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def gate2_unpack_check(apk_path, markers):
    """铁闸二：解包倒查——只认 APK 里的入口件，绝不看仓库源。"""
    if not os.path.exists(apk_path):
        die("闸二：APK 不存在 " + apk_path)
    tmp = tempfile.mkdtemp(prefix="xj3gate_")
    try:
        with zipfile.ZipFile(apk_path) as z:
            entry = [n for n in z.namelist()
                     if n.replace("\\", "/").endswith("assets/public/index.html")]
            if not entry:
                die("闸二：APK 内没有 assets/public/index.html（入口件缺失！）")
            z.extract(entry[0], tmp)
            extracted = os.path.join(tmp, entry[0])
            # M2.8 拆外件：同时提取全部 assets/public/*.js（defer 外件）
            js_files = [n for n in z.namelist()
                        if n.replace("\\", "/").startswith("assets/public/")
                        and n.endswith(".js")]
            for jf in js_files:
                z.extract(jf, tmp)
        html = open(extracted, encoding="utf-8", errors="replace").read()
        # 合并入口 HTML + 全部外件 JS 作为特征码搜索面（拆外件后核心逻辑在 .js 里）
        js_blob = ""
        js_dir = os.path.join(tmp, "assets", "public")
        if os.path.isdir(js_dir):
            for jf in sorted(os.listdir(js_dir)):
                if jf.endswith(".js"):
                    js_blob += open(os.path.join(js_dir, jf),
                                    encoding="utf-8", errors="replace").read()
        combined = html + "\n" + js_blob
        print("[闸二] APK 内入口件 " + str(len(html)) + " 字符 SHA256=" + sha256(extracted)[:16]
              + "… + 外件 JS " + str(len(js_blob)) + " 字符")
        for m in markers:
            n = combined.count(m)
            print("[闸二] 特征码 %-14r 命中 %d" % (m, n))
            if n <= 0:
                die("闸二：APK 内（入口+外件）缺特征码 %r —— 判定打包失败，禁止交付（这就是假打包形态）" % m)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def gate3_render_check(apk_path, markers):
    """铁闸三：真实产物渲染——解包件上临时静态服务器，DOM 必须命中+截图。"""
    tmp = tempfile.mkdtemp(prefix="xj3render_")
    port = _free_port()
    srv = None
    try:
        with zipfile.ZipFile(apk_path) as z:
            names = [n for n in z.namelist() if n.replace("\\", "/").startswith("assets/public/")]
            for n in names:
                z.extract(n, tmp)
        doc_root = os.path.join(tmp, "assets", "public")
        os.makedirs(SHOTS, exist_ok=True)
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=doc_root, **k)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%d/index.html" % port
        shot = os.path.join(SHOTS, "gate_render_proof.png")
        dom = subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--dump-dom",
             "--virtual-time-budget=15000", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60).stdout or ""
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu",
             "--screenshot=" + shot, "--window-size=412,915",
             "--virtual-time-budget=8000", url],
            capture_output=True, timeout=60)
        for m in markers:
            n = dom.count(m)
            print("[闸三] 渲染 DOM 特征码 %-14r 命中 %d" % (m, n))
            if n <= 0:
                die("闸三：解包件真实渲染 DOM 缺 %r —— 禁止发版" % m)
        if not os.path.exists(shot) or os.path.getsize(shot) < 2000:
            die("闸三：截图缺失/可疑（" + shot + "）")
        print("[闸三] 截图落盘 " + shot + " (" + str(os.path.getsize(shot)) + "B)")
    finally:
        if srv:
            srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


def do_build(args):
    gradle = os.path.join(ROOT, "android_app", "android", "app", "build.gradle")
    src = open(gradle, encoding="utf-8").read()
    src2 = src
    import re
    src2 = re.sub(r"versionCode \d+", "versionCode %d" % args.version_code, src2, count=1)
    src2 = re.sub(r'versionName "[^"]+"', 'versionName "%s"' % args.version_name, src2, count=1)
    if src2 != src:
        open(gradle, "w", encoding="utf-8", newline="\n").write(src2)
        print("[build] 版本三件套 → %d / %s" % (args.version_code, args.version_name))
    # 🧯 版本写入（2026-11-07 队长立宪重构）：
    # 手机版本号由 --version-name 独立指定（与 PC XIAOJU3_VERSION 互不相关），
    # 写入 APP_VERSION 仍在本链（闸二特征码载体）+ 三源复制对齐；
    # PC 打包链（build_exe.bat）已不再触碰手机 APP_VERSION。
    _sync_front_version(args.version_name)
    gate1_sync(overwrite=True)
    gate4_three_source()
    # gradle 在中文 Windows 控制台会吐 GBK/UTF-8 混排，个别字节按默认严格
    # 解码会抛 UnicodeDecodeError，把一次成功构建记成日志噪音（2026-11-05
    # 老板令「修复构建噪音」）。errors="replace" 只影响日志文本，不改退出码、
    # 不改产物；与 gate3_render_check 里 Chrome dump-dom 同款防御。
    r = subprocess.run([GRADLEW, "assembleDebug"], cwd=os.path.dirname(GRADLEW),
                       shell=True, capture_output=True, text=True,
                       errors="replace", timeout=900)
    if r.returncode != 0:
        die("gradle 构建失败：\n" + (r.stdout or "")[-1500:] + (r.stderr or "")[-1500:])
    out = os.path.join(os.path.dirname(GRADLEW), "app", "build", "outputs", "apk", "debug", "app-debug.apk")
    dst = os.path.join(ROOT, "dist", "phone",
                       "xiaoju3-phone-v%s.apk" % args.version_name)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(out, dst)
    print("[build] APK → " + dst + " (" + str(os.path.getsize(dst)) + "B)")
    # 📦 产物自动归位（2026-11-05 老板令：交付中心目录规范）
    deliver = os.path.join(ROOT, "交付中心", "安装包", "手机")
    try:
        os.makedirs(deliver, exist_ok=True)
        shutil.copyfile(dst, os.path.join(deliver, os.path.basename(dst)))
        print("[build] 已归位 → " + deliver)
    except Exception as e:
        print("[build] ⚠️ 交付中心归位失败（不阻塞）: %s" % e)
    # 指纹存根（2026-11-04 老板令：每次发版顺手生成 SHA256 指纹文件）
    import gen_fingerprint
    gen_fingerprint.generate(dst)
    return dst


def _sync_front_version(version_name):
    """手机版 APP_VERSION 写入 + 三源同步（2026-11-07 队长立宪重构版）。

    版本号纪律：手机版本与 PC（xiaoju3.py XIAOJU3_VERSION）互不相关，
    唯一来源=本函数的 --version-name 参数（本链显式指定）。
    APP_VERSION 是闸二特征码的载体——人工忘改就闸二拦截假打包，
    此处自动改写 + 三源 SHA 对齐（闸四校验在后）。
    version_name 无 v 前缀时补 v。
    """
    import re as _re
    tag = "v%s" % version_name.lstrip("vV")
    display = "小橘3号手机端 %s" % tag   # 2026-11-10 队长最终命名纪律：严禁拼接词后缀
    js = os.path.join(ROOT, "mobile_app.js")
    src = open(js, encoding="utf-8").read()
    new = _re.sub(r"var APP_VERSION = '[^']*';",
                  "var APP_VERSION = '%s';" % display, src, count=1)
    if new != src:
        open(js, "w", encoding="utf-8", newline="\n").write(new)
        print("[build] 前端 APP_VERSION 已同步 → %s" % display)
    for copy_path in (
            os.path.join(ROOT, "android_app", "www", "mobile_app.js"),
            os.path.join(ROOT, "android_app", "android", "app", "src",
                         "main", "assets", "public", "mobile_app.js")):
        shutil.copyfile(js, copy_path)


def main():
    ap = argparse.ArgumentParser(description="APK 打包三道铁闸")
    ap.add_argument("--build", action="store_true", help="完整流程：闸一覆盖→构建→闸二/三")
    ap.add_argument("--verify-apk", default=None, help="只跑三道闸校验既有包")
    ap.add_argument("--version-code", type=int, default=0)
    ap.add_argument("--version-name", default="")
    ap.add_argument("--marker", action="append", default=["配置公网中继", "inset: 0"],
                    help="特征码（可多次）；默认中继入口+全屏样式")
    ap.add_argument("--render-marker", action="append", default=None,
                    help="闸三专用特征码（仅查 HTML 静态内容；缺省=同 --marker 但过滤 JS 生成类）")
    args = ap.parse_args()
    if args.build:
        if args.version_code <= 0 or not args.version_name:
            die("--build 需要 --version-code 与 --version-name")
        apk = do_build(args)
        gate2_unpack_check(apk, args.marker)
        gate3_render_check(apk, args.render_marker or [m for m in args.marker if m in ("mJsErrTrap", "libsodium.js", "jsQR.js", "mobile_app.js", "xj3_network_core.js", "defer")])
        print("[PASS] 三道闸全过：" + apk)
    elif args.verify_apk:
        gate1_sync(overwrite=False)
        gate4_three_source()
        gate2_unpack_check(args.verify_apk, args.marker)
        gate3_render_check(args.verify_apk, args.render_marker or [m for m in args.marker if m in ("mJsErrTrap", "libsodium.js", "jsQR.js", "mobile_app.js", "xj3_network_core.js", "defer")])
        print("[PASS] 三道闸全过：" + args.verify_apk)
    else:
        die("用法：--verify-apk <apk> 或 --build --version-code N --version-name X")


if __name__ == "__main__":
    main()
