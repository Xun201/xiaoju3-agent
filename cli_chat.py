#!/usr/bin/env python3
"""终端 CLI 入口（T-04，Project: Everywhere 全终端计划）。

薄启动器：REPL 逻辑全部在 xiaoju3.main()（/help 菜单、/gen_log、
/exit；每轮记忆落盘 agent_state/history_terminal.json，跨组契约
2026-10-01）。本文件只负责被 `python cli_chat.py` 或
`bash start_linux.sh --cli` 调起，不承载业务。
"""
import multiprocessing

import xiaoju3

if __name__ == "__main__":
    multiprocessing.freeze_support()   # 与 xiaoju3.__main__ 同口径
    raise SystemExit(xiaoju3.main())
