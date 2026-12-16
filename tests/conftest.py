"""测试公共夹具：把模型后端整体关掉（不碰 GPU、不碰真实进程、不发外网请求）。"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_local_llm(monkeypatch):
    """`app.ai` 的默认后端是本地模型，测试里换成「禁用」，避免真的拉起模型进程。"""
    from app import local_llm

    monkeypatch.setattr(
        local_llm,
        "status",
        lambda: {
            "enabled": False,
            "model": "test-local",
            "model_path": "/nonexistent",
            "port": 8861,
            "up": False,
            "starting": False,
            "pid": None,
            "started_at": None,
            "log_path": "",
        },
    )
    monkeypatch.setattr(local_llm, "warmup", lambda: None)
    monkeypatch.setattr(local_llm, "start", lambda wait=0.0: {"ok": False, "message": "disabled in tests"})
    monkeypatch.setattr(local_llm, "stop", lambda: {"ok": True})
    monkeypatch.setattr(local_llm, "chat", lambda *a, **k: {"ok": False, "message": "disabled in tests"})


@pytest.fixture(autouse=True)
def _offline_llm(monkeypatch):
    """测试不打真实模型：云端 Key 清空、Ollama 视为不可用，最终落在演示引擎上。

    服务器上的 backend/.env 里有真实百炼 Key，不隔离的话跑测试会真的调云端接口。
    """
    from app import ai

    monkeypatch.setattr(ai, "OPENAI_KEY", "")
    monkeypatch.setattr(ai, "OPENAI_BASE", "")
    monkeypatch.setattr(ai, "ollama_available", lambda: False)
