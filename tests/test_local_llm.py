"""本地大模型后端的选路逻辑：本地优先、失败降级，不真的拉起模型。"""

from __future__ import annotations

import pytest

from app import ai, local_llm


def _status(up: bool, enabled: bool = True) -> dict:
    return {
        "enabled": enabled,
        "model": "qwen2.5-3b-instruct",
        "model_path": "/model/ModelScope/Qwen/Qwen2.5-3B-Instruct",
        "port": 8861,
        "up": up,
        "starting": not up,
        "pid": 123 if up else None,
        "started_at": None,
        "log_path": "",
    }


def test_local_first_when_ready(monkeypatch):
    monkeypatch.setattr(local_llm, "status", lambda: _status(up=True))
    monkeypatch.setattr(
        local_llm,
        "chat",
        lambda messages, temperature=0.7, max_tokens=512: {
            "ok": True,
            "reply": "我是服务器上的本地模型",
            "usage": {"prompt_tokens": 8, "completion_tokens": 12},
            "latency_ms": 320,
            "model": "qwen2.5-3b-instruct",
        },
    )
    result = ai.chat([{"role": "user", "content": "你好"}])
    assert result.provider == "local"
    assert "本地模型" in result.reply
    assert result.completion_tokens == 12
    assert ai.status()["provider"] == "local"
    assert ai.list_models()[0] == "qwen2.5-3b-instruct"


def test_local_down_warms_up_and_falls_back(monkeypatch):
    calls = {"warmup": 0}
    monkeypatch.setattr(local_llm, "status", lambda: _status(up=False))
    monkeypatch.setattr(local_llm, "warmup", lambda: calls.__setitem__("warmup", calls["warmup"] + 1))
    result = ai.chat([{"role": "user", "content": "你好"}])
    # 没配云端 Key 也没有 Ollama，最终落到演示引擎
    assert result.provider == "mock"
    assert calls["warmup"] == 1  # 降级的同时顺手预热，下次请求就能用上本地模型


def test_local_disabled_skips(monkeypatch):
    monkeypatch.setattr(local_llm, "status", lambda: _status(up=False, enabled=False))
    calls = {"warmup": 0}
    monkeypatch.setattr(local_llm, "warmup", lambda: calls.__setitem__("warmup", calls["warmup"] + 1))
    ai.chat([{"role": "user", "content": "你好"}])
    assert calls["warmup"] == 0


def test_training_stops_local_model(monkeypatch):
    """训练前必须让本地模型退出，否则 24G 显存不够。"""
    stopped = {"count": 0}
    monkeypatch.setattr(local_llm, "stop", lambda: stopped.__setitem__("count", stopped["count"] + 1))
    from app import llamafactory as lf

    monkeypatch.setattr(lf, "home_ready", lambda: True)
    monkeypatch.setattr(lf, "list_datasets", lambda: [{"name": "alpaca_zh_demo"}])
    monkeypatch.setattr(lf, "serve_status", lambda: {"up": False})
    monkeypatch.setattr(lf, "pid_alive", lambda pid: False)
    monkeypatch.setattr(lf, "start_job", lambda job: {"ok": True, "pid": 99, "message": "已提交"})
    monkeypatch.setattr(lf, "job_status", lambda job: {"status": job.status, "progress": 0, "epoch": 0.0, "loss": None, "alive": True, "has_adapter": False, "total_steps": 0})
    monkeypatch.setattr(lf, "invalidate_cache", lambda: None)

    from fastapi.testclient import TestClient
    import tempfile

    from app.main import create_app

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(db_url=f"sqlite:///{tmp}/llm.db", seed=True)
        with TestClient(app) as client:
            token = client.post(
                "/api/auth/login", json={"username": "teacher", "password": "teacher123"}
            ).json()["access_token"]
            resp = client.post(
                "/api/dev/jobs",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "name": "让出显存",
                    "base_model": "/model/ModelScope/Qwen/Qwen2.5-0.5B-Instruct",
                    "dataset": "alpaca_zh_demo",
                    "template": "qwen",
                    "num_epochs": 1,
                    "max_samples": 8,
                },
            )
            assert resp.status_code == 201, resp.text
    assert stopped["count"] >= 1
