"""退出原因埋点（exit_trace）测试锚。

覆盖：会话落盘、干净退出、异常退出识别、重复记退出只认第一次、
心跳刷新、事件落 agent_events.jsonl、角色隔离（desktop/dashboard 各一份）。
"""
import importlib
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def et(tmp_path, monkeypatch):
    """每个用例一个干净的独立 agent_state 目录。"""
    import exit_trace
    module = importlib.reload(exit_trace)
    monkeypatch.setattr(module, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setattr(module, "_hb_stop", __import__("threading").Event())
    module._session = {}
    module._role = "desktop"
    module._hb_thread = None
    module._exit_logged = False
    yield module
    try:
        module._hb_stop.set()
    except Exception:
        pass


def _read_json(tmp_path, name):
    with open(tmp_path / name, "r", encoding="utf-8") as f:
        return json.load(f)


def test_start_session_writes_trace_and_heartbeat(et, tmp_path):
    et.start_session("desktop")
    assert (tmp_path / ".exit_trace.desktop.json").is_file()
    assert (tmp_path / ".alive_heartbeat.desktop").is_file()
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["session"]["role"] == "desktop"
    assert data["session"]["pid"] == os.getpid()
    assert data["exit"] is None


def test_clean_exit_then_next_start_not_unclean(et, tmp_path):
    et.start_session("desktop")
    assert et.log_exit("quit_app:full_exit", "托盘退出") is True
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["exit"]["reason"] == "quit_app:full_exit"

    module = importlib.reload(et)
    module._state_dir = lambda: str(tmp_path)   # reload 后重新指到临时目录
    module._session = {}
    module._role = "desktop"
    module._exit_logged = False
    prev = module.start_session("desktop")
    assert prev.get("unclean") is False
    assert prev.get("last_reason") == "quit_app:full_exit"


def test_unclean_exit_detected(et, tmp_path):
    et.start_session("desktop")
    # 模拟没走完退出流程就没了：把 exit 抹掉，心跳文件保留
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    data["exit"] = None
    with open(tmp_path / ".exit_trace.desktop.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    module = importlib.reload(et)
    module._state_dir = lambda: str(tmp_path)
    module._session = {}
    module._role = "desktop"
    module._exit_logged = False
    prev = module.start_session("desktop")
    assert prev.get("unclean") is True

    events = (tmp_path / "agent_events.jsonl").read_text(encoding="utf-8").strip().splitlines()
    actions = [json.loads(line)["action"] for line in events]
    assert "unclean_exit" in actions


def test_log_exit_only_first_wins(et, tmp_path):
    et.start_session("desktop")
    assert et.log_exit("first_reason") is True
    assert et.log_exit("second_reason") is False
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["exit"]["reason"] == "first_reason"


def test_log_exit_records_uptime(et, tmp_path):
    et.start_session("desktop")
    et.log_exit("main_finally:legacy")
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["exit"]["uptime_seconds"] >= 0
    assert data["exit"]["role"] == "desktop"


def test_heartbeat_refresh(et, tmp_path):
    et.start_session("desktop")
    path = tmp_path / ".alive_heartbeat.desktop"
    first = path.stat().st_mtime
    time.sleep(0.05)
    et._beat_once()
    assert path.stat().st_mtime >= first


def test_roles_are_isolated(et, tmp_path):
    et.start_session("desktop")
    et.log_exit("desktop_done")

    module = importlib.reload(et)
    module._state_dir = lambda: str(tmp_path)
    module._session = {}
    module._role = "dashboard"
    module._exit_logged = False
    prev = module.start_session("dashboard")
    # dashboard 是第一次启动，不该继承 desktop 的退出记录
    assert prev.get("unclean") is None
    assert (tmp_path / ".exit_trace.dashboard.json").is_file()


def test_last_record_shape(et, tmp_path):
    et.start_session("desktop")
    et.log_exit("hard_exit", "兜底")
    rec = et.last_record()
    assert rec["exit"]["reason"] == "hard_exit"
    assert "heartbeat_age_seconds" in rec
    assert rec["session"]["role"] == "desktop"


def test_broken_trace_file_does_not_crash(et, tmp_path):
    with open(tmp_path / ".exit_trace.desktop.json", "w", encoding="utf-8") as f:
        f.write("{ 这不是 JSON")
    prev = et.start_session("desktop")
    assert isinstance(prev, dict)
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["session"]["role"] == "desktop"


def test_log_exit_without_session_still_writes(et, tmp_path):
    assert et.log_exit("early_exit", "还没 start_session 就退了") is True
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert data["exit"]["reason"] == "early_exit"


def test_stale_process_cannot_claim_session_exit(et, tmp_path):
    """辅助进程早退不能把还活着的会话写成干净退出。"""
    et.start_session("desktop")
    data = _read_json(tmp_path, ".exit_trace.desktop.json")
    # 模拟会话已被另一个进程接管（pid 不是自己）
    data["session"]["pid"] = os.getpid() + 1
    with open(tmp_path / ".exit_trace.desktop.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    assert et.log_exit("atexit", "辅助进程退出") is False
    after = _read_json(tmp_path, ".exit_trace.desktop.json")
    assert after["exit"] is None      # 会话仍算活着
    events = (tmp_path / "agent_events.jsonl").read_text(encoding="utf-8")
    assert "exit_trace_stale" in events
