# -*- coding: utf-8 -*-
"""今日履职数据源修复锚：事件库必须按绝对路径读，且两处都读。"""
import os
import re
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "xiaoju3_dashboard.py")


def main():
    with open(SRC, encoding="utf-8") as f:
        src = f.read()

    fails = []

    # ① 老的相对路径读法必须消失（那正是「永远 0 条」的根因）
    if 'os.path.join("_dev", "agent_events.jsonl")' in src:
        fails.append("仍然用相对路径读 _dev/agent_events.jsonl")

    # ② 必须有绝对路径解析器，且同时覆盖 agent_state 与 _dev 两处
    if "def _duty_event_paths()" not in src:
        fails.append("缺少 _duty_event_paths()")
    if "AGENT_STATE_DIR" not in src:
        fails.append("未读 agent_state 事件库（exit_trace 真正在写的那份）")
    if re.search(r'os\.path\.join\(paths\.DATA_ROOT, "_dev",\s*"agent_events\.jsonl"\)', src) is None:
        fails.append("未读 DATA_ROOT/_dev 事件库（hitl/租约在写的那份）")

    # ③ 接口里必须真的调用解析器（不是定义了没人用）
    m = re.search(r"def api_duty_today\(\):(.*?)\n@app\.route", src, re.S)
    if not m:
        fails.append("找不到 api_duty_today 函数体")
    elif "_duty_event_paths()" not in m.group(1):
        fails.append("api_duty_today 没有调用 _duty_event_paths()")

    # ④ 「察觉」要进明细，否则无 HITL 的日子首屏还是空
    if not re.search(r'kind":\s*"privacy"', src):
        fails.append("察觉结论没有进 items 明细")

    # ⑤ 实际解析出来的路径必须都是绝对路径
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import importlib.util
    spec = importlib.util.spec_from_file_location("dash_mod", SRC)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        fails.append("导入 dashboard 失败: %r" % (e,))
        mod = None
    if mod is not None:
        for p in mod._duty_event_paths():
            if not os.path.isabs(p):
                fails.append("解析出相对路径: %s" % p)

    for f_ in fails:
        print("[FAIL] " + f_)
    if not fails and mod is not None:
        print("[PASS] 事件库绝对路径 + 两处都读 + 察觉到明细")
        for p in mod._duty_event_paths():
            print("       候选: %s  存在=%s" % (p, os.path.exists(p)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
