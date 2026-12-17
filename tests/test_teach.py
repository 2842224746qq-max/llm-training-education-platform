"""教学智能体与在线编程的接口测试：全部离线，不碰模型、不碰容器。

模型与沙箱都用 monkeypatch 替身：出题返回固定 JSON、评分返回固定分数、
代码执行返回固定结果，这样测的是「业务规则与权限」，不是外部服务。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import coding
from app.main import create_app

MODEL_QUESTIONS = json.dumps(
    [
        {"kind": "single", "stem": "提示词工程的目的是？", "options": ["A. 让输出更可控", "B. 让模型变快"],
         "answer": "A", "explanation": "控制输出质量", "score": 5, "rubric": ""},
        {"kind": "judge", "stem": "RAG 需要检索外部资料。", "options": ["对", "错"],
         "answer": "对", "explanation": "检索增强生成", "score": 5, "rubric": ""},
        {"kind": "short", "stem": "说明微调数据准备的两个要点。", "options": [],
         "answer": "质量优先、覆盖目标场景", "explanation": "要点齐全即可", "score": 10,
         "rubric": "每点 5 分"},
    ],
    ensure_ascii=False,
)


def auth(client: TestClient, username: str, password: str) -> dict:
    token = client.post("/api/auth/login", json={"username": username, "password": password}).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("teachdb") / "test.db"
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
def fake_model(monkeypatch):
    """出题与评分都用替身：题目固定 3 道，主观题给 6 分。"""
    from app import teaching

    # 模型“总是就绪”：_ensure_model 内部会去拉起真进程，测试里直接短路
    monkeypatch.setattr(teaching, "_ensure_model", lambda: (True, ""))
    monkeypatch.setattr(
        teaching.local_llm,
        "chat",
        lambda messages, temperature=0.7, max_tokens=512: {
            "ok": True,
            "reply": MODEL_QUESTIONS if "JSON 数组" in messages[-1]["content"] else '{"score": 6, "feedback": "要点基本齐全"}',
            "usage": {},
            "latency_ms": 10,
            "model": "stub",
        },
    )


@pytest.fixture(autouse=True)
def fake_sandbox(monkeypatch):
    monkeypatch.setattr(
        coding,
        "run",
        lambda code, stdin_text="", expected="", timeout_sec=None, memory_mb=256, mode="auto", retry=1: {
            "status": "ok", "stdout": expected + chr(10), "stderr": "",
            "passed": bool(expected), "duration_ms": 42, "backend": "docker",
            "degraded": False, "remote_failed": False,
        },
    )
    monkeypatch.setattr(coding, "sandbox_health", lambda timeout=3.0: {"ok": True, "docker": "stub", "backend": "docker"})


def _offering(teacher) -> dict:
    resp = None
    # offering 从 /api/teach/offerings 取，需要有对应的 client 实例
    return resp  # 占位，实际在测试里直接调用


def test_offerings_and_exams(client, teacher):
    offerings = client.get("/api/teach/offerings", headers=teacher).json()
    assert offerings and offerings[0]["class_name"].startswith("人工智能")
    exams = client.get(f"/api/teach/exams?offering_id={offerings[0]['offering_id']}", headers=teacher).json()
    assert exams and "期末考试" in exams[0]["title"]


def test_generate_edit_delete_publish_flow(client, teacher, student):
    offerings = client.get("/api/teach/offerings", headers=teacher).json()
    offering = offerings[0]
    exams = client.get(f"/api/teach/exams?offering_id={offering['offering_id']}", headers=teacher).json()

    created = client.post(
        "/api/teach/packs",
        headers=teacher,
        json={"offering_id": offering["offering_id"], "exam_id": exams[0]["id"],
              "instruction": "期末复习，出 1 道单选 1 道判断 1 道简答"},
    )
    assert created.status_code == 201, created.text
    pack_id = created.json()["pack_id"]

    detail = client.get(f"/api/teach/packs/{pack_id}", headers=teacher).json()
    assert len(detail["questions"]) == 3
    kinds = {q["kind"] for q in detail["questions"]}
    assert kinds == {"single", "judge", "short"}
    # 通知里必须带教师给的考试事实
    assert "实训楼" in detail["notice"]

    # 删一道简答题 → 只补简答题
    short_q = next(q for q in detail["questions"] if q["kind"] == "short")
    deleted = client.delete(f"/api/teach/questions/{short_q['id']}", headers=teacher).json()
    assert deleted["deficit"].get("short") == 1
    assert len(deleted["added"]) == 1

    # 勾选入库
    single_q = next(q for q in detail["questions"] if q["kind"] == "single")
    assert client.post(f"/api/teach/questions/{single_q['id']}/to-bank", headers=teacher).status_code == 200

    published = client.post(
        f"/api/teach/packs/{pack_id}/publish",
        headers=teacher,
        json={"class_ids": [offering["class_id"]]},
    )
    assert published.status_code == 200, published.text
    publish_id = published.json()["published"][0]

    # 学生：未提交时拿不到答案
    post = client.get(f"/api/teach/posts/{publish_id}", headers=student).json()
    assert post["answer_unlocked"] is False
    assert all("answer" not in q for q in post["questions"])

    # 缺少作答要拒绝
    bad = client.post(f"/api/teach/posts/{publish_id}/submit", headers=student,
                      json={"answers": [{"question_id": post["questions"][0]["id"], "answer": "A"}]})
    assert bad.status_code == 400

    answers = []
    for q in post["questions"]:
        answers.append({"question_id": q["id"],
                        "answer": "A" if q["kind"] == "single" else "对" if q["kind"] == "judge" else "质量和覆盖"})
    submitted = client.post(f"/api/teach/posts/{publish_id}/submit", headers=student, json={"answers": answers})
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["answer_unlocked"] is True
    assert body["score"] == 16.0  # 5 + 5 + 6（主观题替身给 6 分）

    # 提交后可看解析
    result = client.get(f"/api/teach/posts/{publish_id}/result", headers=student).json()
    assert result["score"] == 16.0 and len(result["items"]) == 3
    assert all(item["explanation"] for item in result["items"])

    # 教师复核改分
    subs = client.get(f"/api/teach/posts/{publish_id}/submissions", headers=teacher).json()
    assert len(subs) == 1
    answer_id = subs[0]["answers"][0]["id"]
    graded = client.patch(f"/api/teach/answers/{answer_id}/grade", headers=teacher,
                          json={"score": 2, "reason": "要点不全"})
    assert graded.status_code == 200
    assert graded.json()["submission_score"] != body["score"]

    # 改题后重发：只有改过的题会重置
    client.patch(f"/api/teach/questions/{single_q['id']}", headers=teacher,
                 json={"stem": single_q["stem"] + "（修订）"})
    republished = client.post(f"/api/teach/packs/{pack_id}/republish", headers=teacher,
                              json={"class_ids": [offering["class_id"]]}).json()
    assert republished["version"] == 2
    # 改过的那道题一定要在“变动名单”里；发布后新增的题也算新内容，不强制等于 1 项
    assert single_q["id"] in republished["changed_questions"]
    assert republished["reset_answers"] == 1  # 只有这名学生被改过的那 1 条作答被重置


def test_student_cannot_create_pack(client, student):
    resp = client.post("/api/teach/packs", headers=student,
                       json={"offering_id": 1, "instruction": "出题"})
    assert resp.status_code == 403


def test_student_only_sees_own_class_posts(client, teacher, student):
    posts = client.get("/api/teach/posts", headers=student).json()
    assert isinstance(posts, list)
    for item in posts:
        assert client.get(f"/api/teach/posts/{item['id']}", headers=student).status_code == 200


def test_code_run_uses_sandbox(client, student):
    status = client.get("/api/code/status", headers=student).json()
    assert status["ok"] is True
    problems = client.get("/api/code/problems", headers=student).json()
    assert problems and problems[0]["title"]
    run = client.post("/api/code/run", headers=student,
                      json={"problem_id": problems[0]["id"], "code": "print(30)"})
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["passed"] is True and body["backend"] == "docker"
    assert body["degraded"] is False and body["remote_failed"] is False
    runs = client.get("/api/code/runs", headers=student).json()
    assert runs and runs[0]["problem_id"] == problems[0]["id"]


def test_code_requires_login(client):
    assert client.get("/api/code/problems").status_code == 401
    assert client.get("/api/teach/offerings").status_code == 401
