# -*- coding: utf-8 -*-
"""本地模型不再常驻的锚（2026-11-21 老板令）。

事实链：代码里写死 keep_alive=-1 = Ollama 永不卸载模型，实测 llama-server
常驻吃 5.26GB；与游戏（3.2GB）同开时 Windows 报「虚拟内存不足」→ 全机卡。
修法：统一走 xiaoju3.OLLAMA_KEEP_ALIVE，默认 "30s"（闲置即卸载），
要常驻可设 XIAOJU3_OLLAMA_KEEP_ALIVE=-1。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def test_default_keep_alive_is_not_resident():
    import xiaoju3
    assert xiaoju3.OLLAMA_KEEP_ALIVE != -1
    assert str(xiaoju3.OLLAMA_KEEP_ALIVE).strip() != "-1"


def test_no_hardcoded_resident_in_chat_paths():
    """对话链路上不许再出现写死的常驻参数（只允许显式手动恢复的按钮）。"""
    for name in ("brain.py", "xiaoju3.py"):
        src = _read(name)
        assert '"keep_alive": -1' not in src, \
            "%s 里还有写死的 keep_alive=-1（模型会永不卸载）" % name


def test_chat_paths_use_shared_constant():
    brain = _read("brain.py")
    assert "OLLAMA_KEEP_ALIVE as KEEP_ALIVE" in brain
    assert brain.count('"keep_alive": KEEP_ALIVE') >= 3
    main = _read("main.py")
    assert "OLLAMA_KEEP_ALIVE as KEEP_ALIVE" in main
    assert '"keep_alive": KEEP_ALIVE' in main


def test_env_override_supported():
    """环境变量可覆盖：设 -1 就恢复常驻（留回退口子）。"""
    src = _read("xiaoju3.py")
    assert 'os.environ.get("XIAOJU3_OLLAMA_KEEP_ALIVE"' in src


def test_manual_unload_still_available():
    """「休眠/清空显存」按钮的卸载路径必须还在（keep_alive=0）。"""
    main = _read("main.py")
    assert '"keep_alive": 0' in main
    assert not re.search(r'def .*unload.*\n(?:.*\n){0,6}.*keep_alive": -1', main)
