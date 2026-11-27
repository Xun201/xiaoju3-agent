# -*- coding: utf-8 -*-
"""批197b 手机端连接状态机契约锚（2026-11-27 秘书接手返工后立）。

背景：批197 第一版把门（gate）做对了，但黄条（banner）可见性仍散落在
setConnState()/回前台硬恢复两处，且 [conn] 日志把 banner=false 硬写在字符串里
（假绿，坑库 #48 家族）。老板真机截图就是「欢迎消息已到、门+黄条+Toast 同屏」。

本锚锁四件不许回退的契约：
  1. banner.hidden 赋值只能出现在 renderConnUI() 内（唯一归属）；
  2. linked 分支必须显式把黄条隐藏；
  3. [conn] 日志不得再出现硬写的 gate=/banner=/toast= 常量；
  4. derivePhase 里 visitor 判定必须早于「有中继/有基址」判定；
  5. 身份探测必须走隧道口径 tunnelFetch('/api/identity/status')。

外加一条动态锚：把 derivePhase 的真身抽出来在 node 里跑真值表（不是复写逻辑）。

负向实验（test_negative_*）：把同一套检查函数喂进"坏样本"，必须判红——
证明这些门真的会响，而不是永远 PASS。
"""
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "mobile_app.js")


def read_src():
    return io.open(SRC, encoding="utf-8").read()


def func_span(text, name):
    """返回 (start, end) —— 用花括号配对取函数体，取不到返回 None。"""
    m = re.search(r"function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{", text)
    if not m:
        return None
    i = text.index("{", m.start())
    depth = 0
    for j in range(i, len(text)):
        c = text[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return (m.start(), j + 1)
    return None


def banner_assign_lines(text):
    """所有 `banner.hidden =` 赋值所在的行号（1 基）。"""
    return [i for i, l in enumerate(text.split("\n"), 1) if "banner.hidden =" in l]


def check_banner_single_owner(text):
    span = func_span(text, "renderConnUI")
    assert span, "找不到 renderConnUI"
    start_line = text[:span[0]].count("\n") + 1
    end_line = text[:span[1]].count("\n") + 1
    lines = banner_assign_lines(text)
    assert lines, "renderConnUI 里一处 banner.hidden 赋值都没有——黄条根本没人管"
    outside = [n for n in lines if not (start_line <= n <= end_line)]
    assert not outside, "banner.hidden 在 renderConnUI 之外还有赋值：行 %s" % outside


def check_linked_hides_banner(text):
    span = func_span(text, "renderConnUI")
    body = text[span[0]:span[1]]
    m = re.search(r"if\s*\(phase === 'linked'\)\s*\{(.*?)\n        \}", body, re.S)
    assert m, "renderConnUI 里找不到 linked 分支"
    branch = m.group(1)
    assert "banner.hidden = true" in branch, \
        "linked 分支没有显式隐藏黄条（收到业务消息后黄条会挂着）"


def check_no_hardcoded_log(text):
    bad = []
    for i, l in enumerate(text.split("\n"), 1):
        if "[conn] phase=" not in l:
            continue
        seg = l
        # 允许 "phase=' + phase" 这种拼接，禁止 gate=false / banner=false / toast=false 字面量
        for pat in ("gate=false", "gate=true", "banner=false", "toast=false", "toast=0"):
            if pat in seg:
                bad.append((i, pat))
    assert not bad, "[conn] 日志仍把状态硬写成字面量（假绿）：%s" % bad


def check_visitor_before_connecting(text):
    span = func_span(text, "derivePhase")
    assert span, "找不到 derivePhase"
    body = text[span[0]:span[1]]
    a = body.find("identityCreator === false")
    b = body.find("return 'connecting'")
    assert a != -1 and b != -1, "derivePhase 缺少 visitor 或 connecting 判定"
    assert a < b, "visitor 判定排在 connecting 之后——配了中继的访客永远进不了 visitor"


def check_identity_via_tunnel(text):
    assert "tunnelFetch('/api/identity/status')" in text, \
        "身份探测没走隧道口径（5G 下失败会误判访客→强制弹门）"


def check_probe_counts_as_linked(text):
    """LAN 直连没有 WS 业务帧——探活成功必须能进 linked，否则黄条永亮、消息全进草稿箱。"""
    span = func_span(text, "derivePhase")
    assert span, "找不到 derivePhase"
    body = text[span[0]:span[1]]
    assert "lastProbeOkAt" in body, \
        "derivePhase 没把探活成功算作可达证据（纯局域网形态会永远 connecting）"


def check_conn_judgement_unique(text, html):
    """连通判据唯一化：不许再拿 banner.hidden 当"是否连通"，黄条不许把输入栏顶出屏外。"""
    assert "function isLinked()" in text, "缺少唯一连通判据 isLinked()"
    assert "(banner && !banner.hidden)" not in text, \
        "还有地方拿 banner.hidden 当连通判据（多套状态源复发）"
    assert "isLinked()" in text.split("function isLinked()", 1)[1], "isLinked() 没有任何消费方"
    assert "body { display: flex; flex-direction: column; overflow: hidden; }" in html, \
        "body 没改成纵向 flex——横幅占位会把输入栏顶出屏外"
    assert "flex: 1 1 auto;                /* 批197c" in html, \
        ".app 没改成吃剩余高度（仍固定 100dvh 会把输入栏裁掉）"

CHECKS = [
    check_banner_single_owner,
    check_linked_hides_banner,
    check_no_hardcoded_log,
    check_visitor_before_connecting,
    check_identity_via_tunnel,
    check_probe_counts_as_linked,
]


def test_mobile_conn_state_contract():
    text = read_src()
    for fn in CHECKS:
        fn(text)
    check_conn_judgement_unique(text, io.open(os.path.join(ROOT, "mobile.html"),
                                              encoding="utf-8").read())


def test_negative_checks_do_fire():
    """负向实验：把契约逐条破坏，每个检查都必须判红。"""
    good = read_src()

    # 1) 在 setConnState 里恢复 banner.hidden 赋值 → 唯一归属检查必须红
    broken = good.replace(
        "    function setConnState(ok) {",
        "    function setConnState(ok) {\n        banner.hidden = ok;", 1)
    assert broken != good
    try:
        check_banner_single_owner(broken)
        raise AssertionError("负向样本没被判红：多源 banner.hidden")
    except AssertionError as e:
        assert "renderConnUI 之外" in str(e), str(e)

    # 2) 把 linked 分支的隐藏删掉 → 必须红
    broken = good.replace(
        "            if (banner) { banner.hidden = true; }\n            updateBannerText();\n            hideReconnectToast();",
        "            updateBannerText();\n            hideReconnectToast();", 1)
    assert broken != good
    try:
        check_linked_hides_banner(broken)
        raise AssertionError("负向样本没被判红：linked 不隐藏黄条")
    except AssertionError:
        pass

    # 3) 恢复硬写日志 → 必须红
    broken = good.replace(
        "console.log('[conn] phase=connected", "console.log('[conn] phase=linked")  # no-op 保护
    broken = re.sub(r"console\.log\('\[conn\] phase=linked gate='.*?\);",
                    "console.log('[conn] phase=linked gate=false banner=false toast=false');",
                    good, count=1, flags=re.S)
    assert broken != good
    try:
        check_no_hardcoded_log(broken)
        raise AssertionError("负向样本没被判红：硬写日志")
    except AssertionError as e:
        assert "假绿" in str(e), str(e)

    # 4) 把 visitor 判定换回 connecting 之后 → 必须红
    broken = re.sub(
        r"(if \(st\.identityCreator === false\) \{ return 'visitor'; \})"
        r"(\s*)(if \(st\.relayOn \|\| st\.hasBase \|\| st\.lanAlive\) \{ return 'connecting'; \})",
        r"\3\2\1", good, count=1)
    assert broken != good
    try:
        check_visitor_before_connecting(broken)
        raise AssertionError("负向样本没被判红：visitor 顺序")
    except AssertionError as e:
        assert "visitor 判定排在" in str(e), str(e)

    # 5) 身份探测改回裸 fetch → 必须红
    broken = good.replace("tunnelFetch('/api/identity/status')",
                          "fetch(BASE + '/api/identity/status')", 1)
    assert broken != good
    try:
        check_identity_via_tunnel(broken)
        raise AssertionError("负向样本没被判红：身份探测不走隧道")
    except AssertionError as e:
        assert "隧道口径" in str(e), str(e)


def test_derive_phase_truth_table():
    """动态锚：抽 derivePhase 真身在 node 里跑真值表（不是复写一份逻辑）。"""
    text = read_src()
    span = func_span(text, "derivePhase")
    assert span, "找不到 derivePhase"
    src = text[span[0]:span[1]]

    cases = [
        # 业务帧 10s 前到 → linked（最高优先级证据）
        ({"lastBizAt": "NOW-10000", "now": "NOW", "relayOn": True,
          "identityCreator": False}, "linked"),
        # 无业务帧、WS 开且 1s 内有帧 → linked
        ({"wsOpen": True, "lastFrameAt": "NOW-1000", "now": "NOW"}, "linked"),
        # 业务帧过期、有中继配置 → connecting（不弹门）
        ({"lastBizAt": "NOW-60000", "now": "NOW", "relayOn": True}, "connecting"),
        # 有中继配置但服务端明确说非造物主 → visitor
        ({"now": "NOW", "relayOn": True, "identityCreator": False}, "visitor"),
        # LAN 直连：无 WS 业务帧，但探活 2s 前刚成功 → linked（批197c 回归修复）
        ({"probe": "NOW-2000", "now": "NOW", "hasBase": True, "lanAlive": True}, "linked"),
        # 探活已过期（25s 前）→ 回到 connecting
        ({"probe": "NOW-25000", "now": "NOW", "hasBase": True, "lanAlive": True}, "connecting"),
        # 全无 → unpaired（唯一允许展示配对门的态）
        ({"now": "NOW"}, "unpaired"),
    ]
    js = src + "\nvar __cases = " + json.dumps(cases) + ";\n" + """
var out = [];
for (var i = 0; i < __cases.length; i++) {
    var st = {};
    var c = __cases[i][0];
    for (var k in c) { st[k === 'probe' ? 'lastProbeOkAt' : k] =
        (typeof c[k] === 'string' && c[k].indexOf('NOW') === 0)
        ? eval(c[k].replace(/NOW/g, String(Date.now()))) : c[k]; }
    out.push({got: derivePhase(st), want: __cases[i][1]});
}
console.log(JSON.stringify(out));
"""
    script = os.path.join(ROOT, ".scratch", "_derive_phase_probe.js")
    io.open(script, "w", encoding="utf-8", newline="\n").write(js)
    r = subprocess.run(["node", script], capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    got = json.loads(r.stdout.decode("utf-8").strip().split("\n")[-1])
    bad = [(i, g) for i, g in enumerate(got) if g["got"] != g["want"]]
    assert not bad, "derivePhase 真值表不符：%s" % bad
