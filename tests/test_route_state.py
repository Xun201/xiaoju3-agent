# -*- coding: utf-8 -*-
"""route_state 离线测试：全 mock，不真连网、不真起本地模型。"""
import io
import json
import socket
import sys
import threading
import types
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import route_state  # noqa: E402
from route_state import (  # noqa: E402
    probe_local_model,
    read_cloud_ok,
    reset_state,
    snapshot,
)

EXPECTED_KEYS = {"mode", "cloud_ok", "local_model_ok", "changed_at", "reason"}


class FakeResp:
    def __init__(self, payload=None, raw=None, status=200):
        self.status = status
        if raw is not None:
            self._b = raw
        else:
            self._b = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


# ---------- probe_local_model：三条边界 + 正常 ----------

def test_probe_200_nonempty_tags_true(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: FakeResp({"tags": [{"name": "qwen2.5"}]}))
    assert probe_local_model() is True


def test_probe_200_empty_tags_false(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: FakeResp({"tags": []}))
    assert probe_local_model() is False


def test_probe_timeout_false(monkeypatch):
    def boom(req, timeout):
        raise socket.timeout("timed out")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert probe_local_model() is False


def test_probe_unreachable_false(monkeypatch):
    def boom(req, timeout):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert probe_local_model() is False


def test_probe_http_500_none(monkeypatch):
    def boom(req, timeout):
        raise urllib.error.HTTPError("u", 500, "oops", None, io.BytesIO(b"x"))
    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert probe_local_model() is None


def test_probe_bad_json_none(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: FakeResp(raw=b"not-json"))
    assert probe_local_model() is None


# ---------- read_cloud_ok：拿不到就 None，绝不猜 ----------

def test_cloud_cache_true():
    brain = types.SimpleNamespace(_cloud_probe_cache={"at": 1234.5, "reachable": True})
    assert read_cloud_ok(brain) is True


def test_cloud_cache_false():
    brain = types.SimpleNamespace(_cloud_probe_cache={"at": 1234.5, "reachable": False})
    assert read_cloud_ok(brain) is False


def test_cloud_cache_missing_attr_none():
    assert read_cloud_ok(types.SimpleNamespace()) is None


def test_cloud_cache_never_probed_none():
    # brain 默认占位：at=0.0 且 reachable=True —— 没真探测过，不采信
    brain = types.SimpleNamespace(_cloud_probe_cache={"at": 0.0, "reachable": True})
    assert read_cloud_ok(brain) is None


def test_cloud_module_none_returns_none():
    assert read_cloud_ok(None) is None


def test_cloud_bad_reachable_type_none():
    brain = types.SimpleNamespace(_cloud_probe_cache={"at": 5.0, "reachable": "yes"})
    assert read_cloud_ok(brain) is None


# ---------- snapshot：四种 mode ----------

@pytest.fixture(autouse=True)
def _clean_state():
    reset_state()
    yield
    reset_state()


def test_mode_cloud():
    s = snapshot(cloud_ok=True, local_probe=lambda: True)
    assert s["mode"] == "cloud"
    assert s["reason"] == "云端可用"
    assert set(s) == EXPECTED_KEYS


def test_mode_local():
    s = snapshot(cloud_ok=False, local_probe=lambda: True)
    assert s["mode"] == "local"
    assert s["reason"] == "云端不通，本地模型在跑"


def test_mode_offline():
    s = snapshot(cloud_ok=False, local_probe=lambda: False)
    assert s["mode"] == "offline"
    assert s["reason"] == "都不可用"


def test_mode_unknown_both_none():
    s = snapshot(cloud_ok=None, local_probe=lambda: None)
    assert s["mode"] == "unknown"


def test_mode_unknown_cloud_none_local_true():
    s = snapshot(cloud_ok=None, local_probe=lambda: True)
    assert s["mode"] == "unknown"
    assert s["reason"] == "云端状态未知，本地模型在跑"


def test_mode_unknown_cloud_false_local_none():
    s = snapshot(cloud_ok=False, local_probe=lambda: None)
    assert s["mode"] == "unknown"
    assert s["reason"] == "云端不可用，本地模型状态未知"


def test_mode_unknown_cloud_none_local_false():
    s = snapshot(cloud_ok=None, local_probe=lambda: False)
    assert s["mode"] == "unknown"
    assert s["reason"] == "云端状态未知，本地模型不可用"


# ---------- changed_at：不变不更新、变化才更新 ----------

def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def test_changed_at_updates_only_on_change():
    t1 = datetime(2026, 12, 1, 10, 0, 0)
    t2 = datetime(2026, 12, 1, 10, 5, 0)
    s1 = snapshot(cloud_ok=True, local_probe=lambda: True, now_fn=lambda: t1)
    assert s1["mode"] == "cloud"
    assert s1["changed_at"] == _fmt(t1)  # 首次观察也算一次"变化"
    s2 = snapshot(cloud_ok=True, local_probe=lambda: True, now_fn=lambda: t2)
    assert s2["changed_at"] == _fmt(t1)  # mode 没变，不更新
    s3 = snapshot(cloud_ok=False, local_probe=lambda: True, now_fn=lambda: t2)
    assert s3["mode"] == "local"
    assert s3["changed_at"] == _fmt(t2)  # 变了才更新


def test_changed_at_unknown_to_cloud_counts():
    t1 = datetime(2026, 12, 1, 11, 0, 0)
    t2 = datetime(2026, 12, 1, 11, 1, 0)
    s1 = snapshot(cloud_ok=None, local_probe=lambda: None, now_fn=lambda: t1)
    s2 = snapshot(cloud_ok=True, local_probe=lambda: True, now_fn=lambda: t2)
    assert s1["mode"] == "unknown"
    assert s2["mode"] == "cloud"
    assert s2["changed_at"] == _fmt(t2)


# ---------- 线程安全：并发 snapshot 不炸、结果一致 ----------

def test_snapshot_thread_safe():
    errors = []
    results = []

    def worker():
        try:
            for _ in range(20):
                results.append(snapshot(cloud_ok=True, local_probe=lambda: True))
        except Exception as exc:  # pragma: no cover - 只为把异常带回主线程
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(results) == 160
    assert all(r["mode"] == "cloud" for r in results)
    assert all(r["changed_at"] is not None for r in results)
