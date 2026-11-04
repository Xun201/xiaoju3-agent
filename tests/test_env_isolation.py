# -*- coding: utf-8 -*-
"""环境隔离层覆盖性测试（2026-11-04 环境隔离批）——防漂移锚。

职责：证明"就算哨兵/mock 全失效，测试进程的对外请求也打不到生产"。
四锚：
  a) 隔离值在位（ONEBOT_API_URL=黑洞端口 1）
  b) 双源比对（隔离值 != 生产 .env 真值——生产真值仅瞬时读入比对，即弃）
  c) 覆盖性（生产 .env 全文件扫描，凡对外出口形态键必须都在
     TEST_ISOLATION——生产新增对外键而 conftest 忘同步 → 本测试必红）
  d) 行为级（不 mock：剥掉哨兵直接调 waker.send_qq → 真实 HTTP 打到
     黑洞地址连接失败；裸 requests.post 黑洞地址必抛 ConnectionError）
"""
import os
import re

import pytest

from tests.conftest import TEST_ISOLATION

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILES = [
    os.path.join(ROOT, ".env"),
    os.path.join(ROOT, "xiaoju3_data", ".env"),
    os.path.join(ROOT, "xiaoju3_data", ".env.test"),
]

# 对外出口形态（新增形态须同步 conftest 注释与本表）
def _is_egress_key(key):
    return (key.endswith("_API_URL") or key.endswith("_URL")
            or "TOKEN" in key or key.endswith("_KEY")
            or "SECRET" in key or "PASSWORD" in key
            or "TUNNEL_" in key or "RELAY_" in key
            or key.endswith("_ENABLED"))


def _env_keynames(path):
    """读 .env 键名（utf-8-sig 容 BOM）。只取名字；调用方不得外泄值。"""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if line and not line.startswith("#") and "=" in line:
            out.append(line.partition("=")[0].strip())
    return out


def test_a_isolation_values_in_place():
    """锚 a：隔离硬覆盖在位（conftest 在任何生产 import 前执行）。"""
    assert os.environ["ONEBOT_API_URL"] == "http://127.0.0.1:1"
    assert os.environ["DEEPSEEK_API_KEY"] == "TEST_DUMMY"
    assert os.environ["XIAOJU3_TUNNEL_ENABLED"] == "0"


def test_b_isolated_differs_from_production():
    """锚 b：双源比对——隔离值 != 生产 .env 真值（真值仅瞬时比对即弃）。"""
    prod = {}
    for path in ENV_FILES:
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("export "):
                        line = line[len("export "):].strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, _, v = line.partition("=")
                        prod.setdefault(k.strip(), v.strip())
        except OSError:
            continue
    real = prod.get("ONEBOT_API_URL", "")
    assert real, "生产 .env 应含 ONEBOT_API_URL（否则本锚失去比对意义）"
    assert os.environ["ONEBOT_API_URL"] != real
    assert os.environ["ONEBOT_API_URL"] == "http://127.0.0.1:1"


def test_c_coverage_no_drift():
    """锚 c：覆盖性——生产侧凡对外出口形态键必须在 TEST_ISOLATION。
    生产新增对外键而 conftest 忘同步 → 这里必红（防漂移主锚）。"""
    all_keys = set()
    for path in ENV_FILES:
        all_keys.update(_env_keynames(path))
    egress = sorted(k for k in all_keys if _is_egress_key(k))
    assert egress, "应至少扫描到对外出口键（文件布局变更时更新 ENV_FILES）"
    missing = [k for k in egress if k not in TEST_ISOLATION]
    assert not missing, (
        f"生产 .env 新增对外键未纳入 TEST_ISOLATION：{missing}——"
        f"请在 tests/conftest.py 补黑洞映射后再提交")


def test_d_waker_hits_blackhole_without_mock():
    """锚 d：行为级——剥掉全部哨兵（TEST_MODE/ALLOW_PROACTIVE/OWNER 配齐）
    直接调 waker.send_qq：真实 HTTP 必打到黑洞 127.0.0.1:1 连接失败。
    不 mock 任何东西；环境改动 finally 恢复。"""
    import io
    import contextlib
    import requests

    saved = {k: os.environ.get(k) for k in
             ("XIAOJU3_TEST_MODE", "XIAOJU3_ALLOW_PROACTIVE", "XIAOJU3_OWNER_QQ")}
    try:
        os.environ["XIAOJU3_TEST_MODE"] = "0"
        os.environ["XIAOJU3_ALLOW_PROACTIVE"] = "1"
        os.environ["XIAOJU3_OWNER_QQ"] = "10000"
        from agent_state.plugins.qq_lifemate import waker
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sent = waker.send_qq("隔离层行为锚测试（不得真发）")
        out = buf.getvalue()
        assert sent is False, "黑洞地址不可能发送成功"
        assert "发送异常" in out, f"应记录真实发送异常，实际输出：{out[-300:]}"
        assert "127.0.0.1" in out, f"异常应指向黑洞地址，实际：{out[-300:]}"
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 裸传输层复证：黑洞端口必抛 ConnectionError（零 mock、零哨兵依赖）
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.post("http://127.0.0.1:1/send_private_msg",
                      json={"user_id": 10000, "message": "x"}, timeout=2)
