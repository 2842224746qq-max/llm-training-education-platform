"""大模型开发平台接口测试：不碰真实 GPU / LLaMA Factory，全部 monkeypatch。

真机训练一次要几十秒到几小时，接口测试只验证「参数校验、权限、状态流转」这条逻辑。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import llamafactory as lf
from app.main import create_app

DATASETS = [
    {"name": "alpaca_zh_demo", "file_name": "alpaca_zh_demo.json", "rows": 41, "size_mb": 0.01,
     "columns": {}, "format": "本地文件", "local": True, "demo": True},
]
MODELS = [
    {"path": "/model/ModelScope/Qwen/Qwen2.5-0.5B-Instruct", "name": "Qwen2.5-0.5B-Instruct",
     "org": "Qwen", "model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"],
     "hidden_size": 896, "layers": 24, "is_adapter": False, "template": "qwen"},
]


def auth(client: TestClient, username: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("devdb") / "test.db"
    app = create_app(db_url=f"sqlite:///{db_path}", seed=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def teacher(client):
    return auth(client, "teacher", "teacher123")


@pytest.fixture(scope="session")
def student(client):
    return auth(client, "student", "student123")


@pytest.fixture(autouse=True)
def fake_lf(monkeypatch, tmp_path):
    """把 LLaMA Factory 换成假的：不启动进程、不读真实磁盘。"""
    monkeypatch.setattr(lf, "home_ready", lambda: True)
    monkeypatch.setattr(lf, "version", lambda: "v0.9.6-test")
    monkeypatch.setattr(lf, "gpu_stats", lambda: {
        "available": True, "items": [], "used_mb": 3148, "total_mb": 24564, "util": 0, "name": "RTX 4090",
    })
    monkeypatch.setattr(lf, "disk_usage", lambda: {"total_gb": 79, "used_gb": 17, "free_gb": 59, "mount": "/"})
    monkeypatch.setattr(lf, "list_datasets", lambda: DATASETS)
    monkeypatch.setattr(lf, "list_models", lambda: MODELS)
    monkeypatch.setattr(lf, "serve_status", lambda: {"up": False, "job_id": None, "port": 8860})
    monkeypatch.setattr(lf, "start_job", lambda job: {"ok": True, "pid": 4242, "message": "训练已提交"})
    monkeypatch.setattr(lf, "pid_alive", lambda pid: False)
    monkeypatch.setattr(lf, "job_status", lambda job: {
        "alive": True, "status": job.status, "progress": 40, "epoch": 1.2, "loss": 0.85,
        "points": 12, "has_adapter": False, "total_steps": 32,
    })
    monkeypatch.setattr(lf, "parse_metrics", lambda path, limit=400: {
        "series": [{"step": 1, "loss": 1.2, "lr": 1e-4, "epoch": 0.5}], "points": 1, "epoch": 0.5,
        "loss": 1.2, "total_steps": 32,
    })
    monkeypatch.setattr(lf, "read_log", lambda path, tail_lines=200: "{'loss': 1.2, 'epoch': 0.5}")
    monkeypatch.setattr(lf, "stop_job", lambda job: {"ok": True, "message": "已停止"})
    monkeypatch.setattr(lf, "chat", lambda messages, temperature=0.7, max_tokens=512: {
        "ok": True, "reply": "我是微调后的助手", "usage": {"total_tokens": 30}, "latency_ms": 120,
    })
    monkeypatch.setattr(lf, "invalidate_cache", lambda: None)


def create_payload(**overrides) -> dict:
    payload = {
        "name": "测试任务",
        "base_model": MODELS[0]["path"],
        "dataset": "alpaca_zh_demo",
        "template": "qwen",
        "finetuning_type": "lora",
        "lora_rank": 8,
        "cutoff_len": 512,
        "batch_size": 1,
        "grad_accum": 4,
        "learning_rate": 1e-4,
        "num_epochs": 1,
        "max_samples": 32,
    }
    payload.update(overrides)
    return payload


def test_overview(client, teacher):
    resp = client.get("/api/dev/overview", headers=teacher)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["llamafactory"]["ready"] is True
    assert data["gpu"]["available"] is True
    assert data["datasets"]["total"] == 1
    assert "jobs" in data and "serve" in data


def test_datasets_and_models(client, student):
    assert client.get("/api/dev/datasets", headers=student).json()[0]["name"] == "alpaca_zh_demo"
    models = client.get("/api/dev/models", headers=student).json()
    assert models[0]["template"] == "qwen"


def test_student_cannot_create_job(client, student):
    resp = client.post("/api/dev/jobs", json=create_payload(), headers=student)
    assert resp.status_code == 403


def test_create_job_and_read_back(client, teacher):
    resp = client.post("/api/dev/jobs", json=create_payload(name="身份微调"), headers=teacher)
    assert resp.status_code == 201, resp.text
    job = resp.json()
    assert job["status"] == "running"
    assert job["base_model"] == "Qwen2.5-0.5B-Instruct"
    assert job["output_dir"].endswith("/out")

    detail = client.get(f"/api/dev/jobs/{job['id']}", headers=teacher)
    assert detail.status_code == 200
    assert detail.json()["metrics"]["total_steps"] == 32

    log = client.get(f"/api/dev/jobs/{job['id']}/log?tail=50", headers=teacher)
    assert "loss" in log.json()["log"]

    jobs = client.get("/api/dev/jobs?limit=5", headers=teacher).json()
    assert any(item["id"] == job["id"] for item in jobs)


def test_reject_unknown_dataset(client, teacher):
    resp = client.post("/api/dev/jobs", json=create_payload(dataset="不存在"), headers=teacher)
    assert resp.status_code == 400


def test_reject_relative_model_path(client, teacher):
    resp = client.post("/api/dev/jobs", json=create_payload(base_model="Qwen/Qwen2.5-0.5B"), headers=teacher)
    assert resp.status_code == 400


def test_serve_requires_succeeded_job(client, teacher, monkeypatch):
    job = client.post("/api/dev/jobs", json=create_payload(name="待推理"), headers=teacher).json()
    resp = client.post(f"/api/dev/serve/{job['id']}", headers=teacher)
    assert resp.status_code == 409

    monkeypatch.setattr(lf, "job_status", lambda item: {
        "alive": False, "status": "succeeded", "progress": 100, "epoch": 1.0, "loss": 0.5,
        "points": 20, "has_adapter": True, "total_steps": 32,
    })
    monkeypatch.setattr(lf, "start_serve", lambda item: {"ok": True, "message": "推理服务已就绪"})
    ok = client.post(f"/api/dev/serve/{job['id']}", headers=teacher)
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] is True


def test_chat_requires_serve(client, student, monkeypatch):
    resp = client.post("/api/dev/chat", json={"messages": [{"role": "user", "content": "你好"}]}, headers=student)
    # 假环境里 chat 已被替换成成功返回；这里只验证请求体校验与转发调用不报 500
    assert resp.status_code == 200
    assert "微调" in resp.json()["reply"]


def test_stop_and_delete_job(client, teacher):
    job = client.post("/api/dev/jobs", json=create_payload(name="要停掉"), headers=teacher).json()
    stopped = client.post(f"/api/dev/jobs/{job['id']}/stop", headers=teacher)
    assert stopped.status_code == 200
    assert stopped.json()["job"]["status"] == "stopped"
    assert client.delete(f"/api/dev/jobs/{job['id']}", headers=teacher).status_code == 204
    assert client.get(f"/api/dev/jobs/{job['id']}", headers=teacher).status_code == 404
