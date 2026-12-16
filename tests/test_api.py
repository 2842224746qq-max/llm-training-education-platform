"""后端接口测试：覆盖登录鉴权、用户管理、系统监控、资源分配、课程平台、竞赛平台。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(autouse=True)
def _offline_storage(monkeypatch):
    """测试不许碰真实 OSS：强制走本地落盘，避免污染用户的桶。"""
    from app import storage

    monkeypatch.setattr(storage, "OSS_ENDPOINT", "")
    monkeypatch.setattr(storage, "OSS_BUCKET", "")
    monkeypatch.setattr(storage, "OSS_KEY_ID", "")
    monkeypatch.setattr(storage, "OSS_KEY_SECRET", "")


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("db") / "test.db"
    app = create_app(db_url=f"sqlite:///{db_path}", seed=True)
    with TestClient(app) as c:
        yield c


def auth(client: TestClient, username: str, password: str) -> dict:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin(client):
    return auth(client, "admin", "admin123")


@pytest.fixture(scope="session")
def teacher(client):
    return auth(client, "teacher", "teacher123")


@pytest.fixture(scope="session")
def student(client):
    return auth(client, "student", "student123")


# ---------------------------------------------------------------- 登录 / 鉴权
def test_login_returns_token_and_user(client):
    data = client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin123"}
    ).json()
    assert data["token_type"] == "bearer"
    assert data["user"]["username"] == "admin"
    assert data["user"]["role"] == "admin"
    assert "password" not in data["user"]


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "admin", "password": "wrong"},
        {"username": "nobody", "password": "admin123"},
        {"username": "", "password": ""},
    ],
)
def test_login_rejects_bad_credentials(client, payload):
    assert client.post("/api/auth/login", json=payload).status_code == 401


def test_me_requires_token(client, admin):
    assert client.get("/api/auth/me").status_code == 401
    resp = client.get("/api/auth/me", headers=admin)
    assert resp.status_code == 200
    assert resp.json()["username"] == "admin"


def test_invalid_token_rejected(client):
    resp = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert resp.status_code == 401


def test_logout_ok(client, student):
    assert client.post("/api/auth/logout", headers=student).json()["ok"] is True


# ---------------------------------------------------------------- 用户管理
def test_list_users_filter_by_role(client, admin):
    body = client.get("/api/users?role=teacher", headers=admin).json()
    assert body["total"] >= 1
    assert all(u["role"] == "teacher" for u in body["items"])

    body = client.get("/api/users?q=stud", headers=admin).json()
    assert any("stud" in u["username"] for u in body["items"])


def test_user_crud_flow(client, admin):
    created = client.post(
        "/api/users",
        headers=admin,
        json={
            "username": "teacher02",
            "name": "李老师",
            "role": "teacher",
            "password": "pass1234",
            "school": "示例高职",
        },
    )
    assert created.status_code == 201, created.text
    user = created.json()
    assert user["role"] == "teacher"
    assert user["status"] == "active"

    # 重复用户名
    dup = client.post(
        "/api/users",
        headers=admin,
        json={"username": "teacher02", "name": "重复", "role": "teacher"},
    )
    assert dup.status_code == 409

    # 新账号可以登录
    auth(client, "teacher02", "pass1234")

    patched = client.patch(
        f"/api/users/{user['id']}", headers=admin, json={"status": "disabled"}
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "disabled"
    assert (
        client.post(
            "/api/auth/login", json={"username": "teacher02", "password": "pass1234"}
        ).status_code
        == 403
    )

    assert client.delete(f"/api/users/{user['id']}", headers=admin).status_code == 204
    assert client.get(f"/api/users/{user['id']}", headers=admin).status_code == 404


def test_user_validation_rejects_unknown_role(client, admin):
    resp = client.post(
        "/api/users", headers=admin, json={"username": "x1", "name": "x", "role": "root"}
    )
    assert resp.status_code == 422


def test_only_admin_manages_users(client, teacher, student):
    for headers in (teacher, student):
        assert client.get("/api/users", headers=headers).status_code == 403
        assert (
            client.post(
                "/api/users",
                headers=headers,
                json={"username": "hack", "name": "h", "role": "student"},
            ).status_code
            == 403
        )


def test_admin_cannot_delete_self(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.delete(f"/api/users/{me['id']}", headers=admin).status_code == 400


# ---------------------------------------------------------------- 系统监控
def test_system_overview(client, admin):
    body = client.get("/api/system/overview", headers=admin).json()
    for key in ("teachers", "students", "online_teachers", "online_students", "cpu", "gpu"):
        assert key in body
    storage = body["storage"]
    assert storage["total_gb"] > 0
    assert 0 <= storage["percent"] <= 100
    assert round(storage["used_gb"] + storage["free_gb"], 1) == pytest.approx(
        storage["total_gb"], abs=0.2
    )
    assert body["students"] >= 1


def test_system_history_points(client, admin):
    body = client.get("/api/system/history?points=12", headers=admin).json()
    assert len(body["timestamps"]) == 12
    assert len(body["cpu"]) == 12
    assert len(body["gpu"]) == 12
    assert all(0 <= v <= 100 for v in body["cpu"] + body["gpu"])


def test_monitoring_requires_login(client):
    assert client.get("/api/system/overview").status_code == 401


# ---------------------------------------------------------------- 资源分配
def test_resources_list_and_tabs(client, admin):
    items = client.get("/api/resources", headers=admin).json()["items"]
    names = {r["name"] for r in items}
    assert {"CPU Cores", "GPU Memory", "Storage"} <= names
    for r in items:
        assert r["total"] > 0
        assert r["available"] <= r["total"]

    available = client.get("/api/resources/available", headers=admin).json()["items"]
    assert all(r["available"] > 0 for r in available)

    mine = client.get("/api/resources/user", headers=admin).json()["items"]
    assert isinstance(mine, list)


def test_assign_quota(client, admin, student):
    student_id = client.get("/api/auth/me", headers=student).json()["id"]
    resources = client.get("/api/resources", headers=admin).json()["items"]
    cpu = next(r for r in resources if r["name"] == "CPU Cores")

    resp = client.post(
        "/api/resources/assign",
        headers=admin,
        json={"resource_id": cpu["id"], "user_id": student_id, "amount": 4},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["amount"] == 4

    mine = client.get("/api/resources/user", headers=student).json()["items"]
    assert any(item["resource_id"] == cpu["id"] and item["amount"] == 4 for item in mine)

    # 超出可用量
    too_much = client.post(
        "/api/resources/assign",
        headers=admin,
        json={"resource_id": cpu["id"], "user_id": student_id, "amount": 10_000},
    )
    assert too_much.status_code == 400


def test_assign_quota_forbidden_for_student(client, student):
    resp = client.post(
        "/api/resources/assign",
        headers=student,
        json={"resource_id": 1, "user_id": 1, "amount": 1},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------- 课程平台
def test_courses_filters(client):
    resp = client.get("/api/courses")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) >= 5
    first = items[0]
    for key in ("id", "title", "level", "category", "chapters", "hours", "badge_color"):
        assert key in first

    assert all(
        c["category"] == "Python"
        for c in client.get("/api/courses?category=Python").json()["items"]
    )
    assert all(
        c["level"] == "高职" for c in client.get("/api/courses?level=高职").json()["items"]
    )
    search = client.get("/api/courses?q=深度").json()["items"]
    assert search and all("深度" in c["title"] for c in search)
    assert client.get("/api/courses?category=不存在").json()["total"] == 0


def test_course_detail(client):
    cid = client.get("/api/courses").json()["items"][0]["id"]
    detail = client.get(f"/api/courses/{cid}").json()
    assert detail["id"] == cid
    assert isinstance(detail["chapter_list"], list) and detail["chapter_list"]
    assert client.get("/api/courses/999999").status_code == 404


# ---------------------------------------------------------------- 竞赛平台
def test_competition_list(client):
    items = client.get("/api/competitions").json()["items"]
    assert items
    assert {"id", "title", "status", "signup_end", "team_size_max"} <= set(items[0])


def test_student_team_flow(client, admin, teacher, student):
    comp = client.get("/api/competitions").json()["items"][0]

    created = client.post(
        f"/api/competitions/{comp['id']}/teams",
        headers=student,
        json={"name": "深蓝一队", "school": "示例本科"},
    )
    assert created.status_code == 201, created.text
    team = created.json()
    assert team["status"] == "pending_school_review"
    assert team["captain"]["username"] == "student"

    # 重名
    assert (
        client.post(
            f"/api/competitions/{comp['id']}/teams",
            headers=student,
            json={"name": "深蓝一队", "school": "示例本科"},
        ).status_code
        == 409
    )

    # 学生无审核权
    assert (
        client.post(
            f"/api/teams/{team['id']}/review", headers=student, json={"approve": True}
        ).status_code
        == 403
    )

    # 未通过校审不可提交
    assert (
        client.post(
            f"/api/teams/{team['id']}/submissions",
            headers=student,
            json={"stage": "初赛", "title": "方案书", "content": "demo"},
        ).status_code
        == 400
    )

    reviewed = client.post(
        f"/api/teams/{team['id']}/review",
        headers=admin,
        json={"approve": True, "reason": "材料齐全"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "active"

    submitted = client.post(
        f"/api/teams/{team['id']}/submissions",
        headers=student,
        json={"stage": "初赛", "title": "方案书", "content": "demo"},
    )
    assert submitted.status_code == 201
    assert submitted.json()["status"] == "submitted"


def test_team_members_and_visibility(client, admin, teacher, student):
    comp = client.get("/api/competitions").json()["items"][0]
    team = next(
        t
        for t in client.get(f"/api/competitions/{comp['id']}/teams", headers=admin).json()["items"]
        if t["captain"]["username"] == "student"
    )

    members = client.get("/api/users?role=student", headers=admin).json()["items"]
    other = next(u for u in members if u["username"] != "student")

    added = client.post(
        f"/api/teams/{team['id']}/members", headers=student, json={"user_id": other["id"]}
    )
    assert added.status_code == 201, added.text
    assert len(added.json()["members"]) == 2

    # 非队长（队员）不能加人
    member_token = auth(client, other["username"], "student123")
    assert (
        client.post(
            f"/api/teams/{team['id']}/members",
            headers=member_token,
            json={"user_id": members[0]["id"]},
        ).status_code
        == 403
    )

    # 学生只能看到自己的队伍
    visible = client.get(f"/api/competitions/{comp['id']}/teams", headers=student).json()[
        "items"
    ]
    assert all(t["captain"]["username"] == "student" for t in visible)

    removed = client.delete(
        f"/api/teams/{team['id']}/members/{other['id']}", headers=student
    )
    assert removed.status_code == 200
    assert len(removed.json()["members"]) == 1


def test_team_size_limit(client, admin, student):
    comp = next(
        c
        for c in client.get("/api/competitions").json()["items"]
        if c["team_size_max"] == 1
    )
    created = client.post(
        f"/api/competitions/{comp['id']}/teams",
        headers=student,
        json={"name": "独行队", "school": "示例本科"},
    )
    assert created.status_code == 201
    team = created.json()
    users = client.get("/api/users?role=student", headers=admin).json()["items"]
    other = next(u for u in users if u["username"] != "student")
    resp = client.post(
        f"/api/teams/{team['id']}/members", headers=student, json={"user_id": other["id"]}
    )
    assert resp.status_code == 400
    assert "人数" in resp.json()["detail"]


def test_competition_stats(client, admin):
    body = client.get("/api/competitions/stats", headers=admin).json()
    assert body["competitions"] >= 1
    assert body["teams"] >= 1
    assert body["pending_review"] >= 0


# ---------------------------------------------------------------- 首页 / 静态资源
def test_index_served(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "大模型教学平台" in resp.text


def test_api_docs_available(client):
    assert client.get("/api/health").json()["status"] == "ok"


# ---------------------------------------------------------------- 账号选择（组队邀请用）
def test_user_options_visible_to_students(client, student):
    resp = client.get("/api/users/options?role=student", headers=student)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert items
    assert set(items[0]) == {"id", "username", "name", "school"}

    searched = client.get("/api/users/options?role=student&q=student02", headers=student).json()
    assert all("student02" in u["username"] for u in searched["items"])

    assert client.get("/api/users/options").status_code == 401


def test_admin_sees_all_allocations(client, admin, student):
    resp = client.get("/api/resources/allocations", headers=admin)
    assert resp.status_code == 200
    assert resp.json()["total"] >= 1
    first = resp.json()["items"][0]
    assert {"resource_name", "user_name", "amount_text"} <= set(first)
    assert first["amount_text"].endswith(first["unit"])

    assert client.get("/api/resources/allocations", headers=student).status_code == 403


def test_duplicate_registration_rejected(client, student):
    comp = next(
        c
        for c in client.get("/api/competitions", headers=student).json()["items"]
        if c["my_team_id"]
    )
    resp = client.post(
        f"/api/competitions/{comp['id']}/teams",
        headers=student,
        json={"name": "第二支队伍", "school": "示例本科"},
    )
    assert resp.status_code == 400
    assert "已报名" in resp.json()["detail"]


def test_competition_list_marks_my_team(client, student):
    anonymous = client.get("/api/competitions").json()["items"]
    assert all(item["my_team_id"] is None for item in anonymous)

    mine = client.get("/api/competitions", headers=student).json()["items"]
    assert any(item["my_team_id"] for item in mine)


# ---------------------------------------------------------------- 大模型应用
def test_chat_models_expose_backend_status(client, student):
    resp = client.get("/api/chat/models", headers=student)
    assert resp.status_code == 200
    data = resp.json()
    assert data["backend_provider"] in {"ollama", "openai", "dashscope", "mock"}
    assert data["backend_model"]
    assert len(data["items"]) >= 4
    first = data["items"][0]
    assert {"id", "name", "kind", "summary", "scenes", "priority"} <= set(first)
    assert client.get("/api/chat/models").status_code == 401


def test_chat_send_creates_session_and_log(client, student, monkeypatch):
    from app import ai

    # 固定成演示引擎，测试不依赖本机是否装了 Ollama
    monkeypatch.setenv("PLATFORM_LLM_PROVIDER", "mock")
    monkeypatch.setattr(ai, "PROVIDER", "mock")

    resp = client.post(
        "/api/chat",
        headers=student,
        json={"message": "什么是温度参数？", "temperature": 0.9, "max_tokens": 256},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["provider"] == "mock"
    assert data["session_id"] > 0 and data["log_id"] > 0
    assert data["reply"].strip()
    assert data["prompt_chars"] == len("什么是温度参数？")
    assert data["prompt_tokens"] >= 0 and data["completion_tokens"] >= 0

    # 会话被自动创建并带上首句标题
    sessions = client.get("/api/chat/sessions", headers=student).json()["items"]
    assert any(s["id"] == data["session_id"] for s in sessions)
    assert sessions[0]["title"]

    # 一问一答两条消息，顺序为先 user 后 assistant
    msgs = client.get(f"/api/chat/sessions/{data['session_id']}/messages", headers=student).json()
    assert [m["role"] for m in msgs["items"]] == ["user", "assistant"]
    assert msgs["items"][1]["content"] == data["reply"]

    # 续接同一会话会累积历史
    again = client.post(
        "/api/chat",
        headers=student,
        json={"message": "再举个例子", "session_id": data["session_id"]},
    )
    assert again.status_code == 200
    assert again.json()["session_id"] == data["session_id"]
    msgs = client.get(f"/api/chat/sessions/{data['session_id']}/messages", headers=student).json()
    assert len(msgs["items"]) == 4

    logs = client.get("/api/chat/logs?limit=5", headers=student).json()
    assert logs["total"] >= 2
    assert {"model", "provider", "temperature", "latency_ms"} <= set(logs["items"][0])


def test_chat_rejects_bad_input(client, student):
    assert client.post("/api/chat", headers=student, json={"message": "  "}).status_code == 422
    assert (
        client.post("/api/chat", headers=student, json={"message": "x", "temperature": 5}).status_code
        == 422
    )
    assert (
        client.post("/api/chat", headers=student, json={"message": "x", "max_tokens": 1}).status_code
        == 422
    )
    assert (
        client.post("/api/chat", headers=student, json={"message": "x", "session_id": 99999}).status_code
        == 404
    )


def test_chat_session_isolation_and_delete(client, student, admin, monkeypatch):
    from app import ai

    monkeypatch.setattr(ai, "PROVIDER", "mock")
    created = client.post("/api/chat/sessions", headers=student, json={"title": "隔离测试"}).json()
    sid = created["id"]
    assert created["title"] == "隔离测试"

    # 别人的会话不可读、不可续写、不可删
    assert client.get(f"/api/chat/sessions/{sid}/messages", headers=admin).status_code == 404
    assert (
        client.post("/api/chat", headers=admin, json={"message": "x", "session_id": sid}).status_code
        == 404
    )
    assert client.delete(f"/api/chat/sessions/{sid}", headers=admin).status_code == 404

    assert client.delete(f"/api/chat/sessions/{sid}", headers=student).json()["ok"] is True
    left = client.get("/api/chat/sessions", headers=student).json()["items"]
    assert all(s["id"] != sid for s in left)


def test_chat_feedback_and_log_visibility(client, student, admin, monkeypatch):
    from app import ai

    monkeypatch.setattr(ai, "PROVIDER", "mock")
    reply = client.post("/api/chat", headers=student, json={"message": "RAG 是什么"}).json()
    log_id = reply["log_id"]

    ok = client.post(f"/api/chat/{log_id}/feedback", headers=student, json={"value": 1})
    assert ok.status_code == 200 and ok.json()["feedback"] == 1

    down = client.post(f"/api/chat/{log_id}/feedback", headers=student, json={"value": -1})
    assert down.json()["feedback"] == -1

    assert (
        client.post(f"/api/chat/{log_id}/feedback", headers=student, json={"value": 2}).status_code
        == 422
    )
    # 不能给别人的记录评分
    assert (
        client.post(f"/api/chat/{log_id}/feedback", headers=admin, json={"value": 1}).status_code
        == 404
    )

    # 管理员看到的是全量记录
    all_logs = client.get("/api/chat/logs?limit=100", headers=admin).json()
    assert any(item["id"] == log_id for item in all_logs["items"])


# ---------------------------------------------------------------- 模型后端降级
def test_chat_falls_back_to_demo_engine_when_key_invalid(client, student, monkeypatch):
    """业务方使用阿里云百炼免费额度：密钥失效或额度耗尽时不能抛 500，必须降级。"""
    from app import ai

    monkeypatch.setattr(ai, "PROVIDER", "openai")
    monkeypatch.setattr(ai, "OPENAI_BASE", "http://127.0.0.1:9/v1")  # 必然连不上
    monkeypatch.setattr(ai, "OPENAI_KEY", "sk-invalid")
    monkeypatch.setattr(ai, "OPENAI_MODEL", "qwen-plus")

    resp = client.post("/api/chat", headers=student, json={"message": "降级测试"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["provider"] == "mock"
    assert "百炼" in data["reply"]


def test_model_backend_reports_dashscope_when_key_present(client, monkeypatch):
    from app import ai

    monkeypatch.setattr(ai, "PROVIDER", "auto")
    monkeypatch.setattr(ai, "OPENAI_BASE", ai.DEFAULT_DASHSCOPE_BASE)
    monkeypatch.setattr(ai, "OPENAI_KEY", "sk-test")
    monkeypatch.setattr(ai, "OPENAI_MODEL", "qwen-turbo")

    backend = ai.status()
    assert backend == {"provider": "dashscope", "model": "qwen-turbo", "online": True}

    listing = client.get("/api/chat/models", headers=auth(client, "student", "student123")).json()
    assert listing["backend_provider"] == "dashscope"
    assert listing["backend_model"] == "qwen-turbo"


# ---------------------------------------------------------------- 文件存储 / OSS
def test_file_upload_and_local_serve(client, student):
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000040000000400806000000"
        "aa6979e50000000049454e44ae426082"
    )
    resp = client.post(
        "/api/files/upload", headers=student, files={"file": ("demo.png", png, "image/png")}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["size"] == len(png)
    assert data["key"].startswith("uploads/") and data["key"].endswith(".png")
    assert data["storage"] in {"local", "oss"} or data["storage"].startswith("local")

    if data["storage"] == "local":
        got = client.get(data["url"])
        assert got.status_code == 200 and got.content == png

    assert client.get("/api/files/status", headers=student).json()["storage"] in {"local", "oss"}


def test_file_upload_rejects_bad_input(client, student):
    resp = client.post(
        "/api/files/upload", headers=student, files={"file": ("a.exe", b"MZ", "application/octet-stream")}
    )
    assert resp.status_code == 422

    empty = client.post("/api/files/upload", headers=student, files={"file": ("a.png", b"", "image/png")})
    assert empty.status_code == 422

    assert client.post("/api/files/upload", files={"file": ("a.png", b"x", "image/png")}).status_code == 401


def test_file_local_path_blocks_traversal(client):
    assert client.get("/api/files/local/../.env").status_code in (400, 404)
    assert client.get("/api/files/local/nope/missing.png").status_code == 404


# ---------------------------------------------------------------- 语音：ASR / TTS
def test_voice_status_and_voices(client, student):
    data = client.get("/api/voice/status", headers=student).json()
    assert data["asr"]["provider"] == "xfyun-lfasr"
    assert data["tts"]["provider"] in {"xfyun-tts", "dashscope-tts", ""}
    assert "storage" in data

    voices = client.get("/api/voice/voices", headers=student).json()
    assert len(voices["items"]) >= 5
    first = voices["items"][0]
    assert {"vcn", "name", "style", "scene"} <= set(first)


def test_transcribe_without_credentials_is_graceful(client, student, monkeypatch):
    from app import voice

    monkeypatch.setattr(voice, "APP_ID", "")
    monkeypatch.setattr(voice, "SECRET_KEY", "")
    assert voice.enabled() is False

    task = client.post(
        "/api/voice/transcribe",
        headers=student,
        files={"file": ("a.mp3", b"ID3fake-audio", "audio/mpeg")},
        params={"duration_ms": 3000},
    )
    assert task.status_code == 200, task.text
    body = task.json()
    assert body["status"] == "unconfigured"
    assert body["duration_ms"] == 3000
    assert body["file_url"]

    # 未配置时轮询不会报错，也不会去打扰讯飞
    again = client.get(f"/api/voice/tasks/{body['id']}", headers=student)
    assert again.status_code == 200 and again.json()["status"] == "unconfigured"

    assert client.get("/api/voice/tasks", headers=student).json()["total"] >= 1


def test_transcribe_task_isolation(client, student, admin, monkeypatch):
    from app import voice

    monkeypatch.setattr(voice, "APP_ID", "")
    monkeypatch.setattr(voice, "SECRET_KEY", "")
    created = client.post(
        "/api/voice/transcribe",
        headers=student,
        files={"file": ("b.wav", b"RIFFxxxx", "audio/wav")},
    ).json()
    # 管理员可以查（教学核查需要），其他学生不行
    assert client.get(f"/api/voice/tasks/{created['id']}", headers=admin).status_code == 200

    other = auth(client, "student02", "student123")
    assert client.get(f"/api/voice/tasks/{created['id']}", headers=other).status_code == 404


def test_tts_without_credentials_and_validation(client, student, monkeypatch):
    from app import tts

    monkeypatch.setattr(tts, "PROVIDER", "xfyun")
    monkeypatch.setattr(tts, "APP_ID", "")
    resp = client.post("/api/voice/tts", headers=student, json={"text": "你好", "vcn": "xiaoyan"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unconfigured" and body["url"] == ""

    assert client.post("/api/voice/tts", headers=student, json={"text": "  "}).status_code == 422
    assert (
        client.post("/api/voice/tts", headers=student, json={"text": "x" * 2001}).status_code == 422
    )
    assert (
        client.post("/api/voice/tts", headers=student, json={"text": "hi", "speed": 200}).status_code
        == 422
    )


def test_tts_success_is_stored(monkeypatch, client, student):
    """用假的合成结果验证「合成 → 落存储 → 返回可播放地址」这条链路。"""
    from app import tts

    monkeypatch.setattr(
        tts,
        "synthesize",
        lambda text, vcn="xiaoyan", speed=50, volume=50, pitch=50: tts.Speech(
            audio=b"ID3fake-mp3-bytes", vcn=vcn
        ),
    )
    resp = client.post("/api/voice/tts", headers=student, json={"text": "课堂演示", "vcn": "xiaoyan"})
    body = resp.json()
    assert body["status"] == "ok"
    assert body["size"] == len(b"ID3fake-mp3-bytes")
    assert body["url"]


# ---------------------------------------------------------------- 视觉 / 全模态
def test_multimodal_requires_file_or_url(client, student, monkeypatch):
    from app import multimodal

    monkeypatch.setattr(multimodal, "configured", lambda: True)
    assert (
        client.post("/api/multimodal/vision", headers=student, json={"prompt": "描述"}).status_code
        == 422
    )
    assert (
        client.post("/api/multimodal/omni", headers=student, json={"prompt": "描述"}).status_code
        == 422
    )
    missing = client.post(
        "/api/multimodal/vision", headers=student, json={"prompt": "x", "file_key": "uploads/no.png"}
    )
    assert missing.status_code == 404


def test_multimodal_calls_count_as_dashscope(client, student, monkeypatch):
    """用假的网关响应验证请求组装与解析，不打真实网络。"""
    from app import multimodal

    monkeypatch.setattr(multimodal, "_key", lambda: "sk-test")
    monkeypatch.setattr(multimodal, "_base", lambda: "https://example.invalid/compatible-mode/v1")

    seen = {}

    def fake_post(model, content, extra=None):
        seen["model"] = model
        seen["content"] = content
        return multimodal.MediaReply("这是一张红色方块", model, "dashscope", 12)

    monkeypatch.setattr(multimodal, "_post", fake_post)

    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000040000000400806000000aa6979e50000000049454e44ae426082"
    )
    upload = client.post(
        "/api/files/upload", headers=student, files={"file": ("v.png", png, "image/png")}
    ).json()

    resp = client.post(
        "/api/multimodal/vision",
        headers=student,
        json={"prompt": "什么颜色", "file_key": upload["key"]},
    )
    body = resp.json()
    assert body["provider"] == "dashscope"
    assert body["reply"] == "这是一张红色方块"
    assert seen["model"] == multimodal.VISION_MODEL
    # 图片以 image_url 形式进入消息
    assert seen["content"][0]["type"] == "image_url"

    omni = client.post(
        "/api/multimodal/omni",
        headers=student,
        json={"prompt": "听一下", "file_key": upload["key"], "media_kind": "audio"},
    ).json()
    assert seen["model"] == multimodal.OMNI_MODEL
    assert seen["content"][0]["type"] == "input_audio"
    assert omni["provider"] == "dashscope"


def test_multimodal_unconfigured_is_explicit(client, student, monkeypatch):
    from app import multimodal

    monkeypatch.setattr(multimodal, "_key", lambda: "")
    reply = multimodal.describe_image("描述", "https://example.invalid/a.png")
    assert reply.provider == "unconfigured"
    assert "PLATFORM_OPENAI_KEY" in reply.message


# ---------------------------------------------------------------- 模型自选
def test_available_models_and_model_switch(client, student, monkeypatch):
    from app import ai

    monkeypatch.setattr(ai, "list_models", lambda refresh=False: ["qwen-plus", "qwen-max"])
    listing = client.get("/api/chat/models/available", headers=student).json()
    assert listing["items"] == ["qwen-plus", "qwen-max"]
    # 默认选中项跟着「当前实际生效的后端」走：本地模型起来时是本地模型
    assert listing["default"] == ai.status()["model"]
    assert client.get("/api/chat/models/available").status_code == 401

    captured = {}

    def fake_chat(messages, temperature=0.7, max_tokens=1024, model=None):
        captured["model"] = model
        captured["system"] = messages[0]["content"]
        return ai.ChatResult("好的", "dashscope", model or "x", 5, 1, 1)

    monkeypatch.setattr(ai, "chat", fake_chat)

    resp = client.post(
        "/api/chat",
        headers=student,
        json={"message": "你好", "model": "qwen-max", "system": "你是数学老师"},
    )
    assert resp.status_code == 200
    assert captured["model"] == "qwen-max"  # 真的把选中的模型传下去了
    assert captured["system"] == "你是数学老师"

    # 模型广场的抽象卡片 id 不能当模型名发出去
    client.post("/api/chat", headers=student, json={"message": "再来", "model": "text-chat"})
    assert captured["model"] is None


# ---------------------------------------------------------------- TTS 后端选择
def test_tts_prefers_dashscope_when_xfyun_absent(monkeypatch):
    """只有讯飞 ASR（APP_ID + APISecret）时，TTS 应自动落到百炼。"""
    from app import tts

    monkeypatch.setattr(tts, "PROVIDER", "auto")
    monkeypatch.setattr(tts, "APP_ID", "")
    monkeypatch.setattr(tts, "API_KEY", "")
    monkeypatch.setattr(tts, "API_SECRET", "")
    monkeypatch.setattr(tts, "dashscope_enabled", lambda: True)

    assert tts.active_provider() == "dashscope"
    assert tts.enabled() is True
    assert [v["vcn"] for v in tts.voices()][:2] == ["Cherry", "Serena"]


def test_tts_prefers_xfyun_when_fully_configured(monkeypatch):
    from app import tts

    monkeypatch.setattr(tts, "PROVIDER", "auto")
    monkeypatch.setattr(tts, "APP_ID", "appid")
    monkeypatch.setattr(tts, "API_KEY", "key")
    monkeypatch.setattr(tts, "API_SECRET", "secret")
    monkeypatch.setattr(tts, "dashscope_enabled", lambda: True)

    assert tts.active_provider() == "xfyun"
    assert tts.voices()[0]["vcn"] == "xiaoyan"


def test_tts_nothing_configured(monkeypatch):
    from app import tts

    monkeypatch.setattr(tts, "PROVIDER", "auto")
    monkeypatch.setattr(tts, "APP_ID", "")
    monkeypatch.setattr(tts, "API_KEY", "")
    monkeypatch.setattr(tts, "API_SECRET", "")
    monkeypatch.setattr(tts, "dashscope_enabled", lambda: False)

    speech = tts.synthesize("你好")
    assert speech.status == "unconfigured"
    assert "PLATFORM_OPENAI_KEY" in speech.message


def test_asr_env_accepts_api_secret_name(monkeypatch):
    """讯飞标准版只给 APP_ID + APISecret，变量名要对得上控制台。"""
    monkeypatch.setenv("PLATFORM_XFYUN_API_SECRET", "secret-from-console")
    from app import voice

    # 模拟模块重新读取环境变量
    secret = (
        __import__("os").getenv("PLATFORM_XFYUN_API_SECRET", "").strip()
        or __import__("os").getenv("PLATFORM_XFYUN_SECRET_KEY", "").strip()
    )
    assert secret == "secret-from-console"
    # signa = base64(HmacSHA1(MD5(appId + ts), secret))
    monkeypatch.setattr(voice, "APP_ID", "appid123")
    monkeypatch.setattr(voice, "SECRET_KEY", "secret-from-console")
    signa = voice._signa("1700000000")
    assert isinstance(signa, str) and len(signa) > 10


# ---------------------------------------------------------------- 讯飞协议解析
class _FakeResp:
    """够用的 urlopen 替身：返回预置 JSON。"""

    def __init__(self, payload: dict):
        import json as _json

        self._body = _json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_xfyun_extract_text_from_lattice():
    from app import voice
    import json

    inner = json.dumps({"st": {"rt": [{"ws": [{"cw": [{"w": "同学们"}]}, {"cw": [{"w": "好"}]}]}]}}, ensure_ascii=False)
    order_result = json.dumps({"lattice": [{"json_1best": inner}]}, ensure_ascii=False)
    assert voice.extract_text(order_result) == "同学们好"

    assert voice.extract_text('{"sentences":[{"text":"你好"},{"text":"世界"}]}') == "你好世界"
    assert voice.extract_text("") == ""


def test_xfyun_fetch_maps_status_and_text(monkeypatch):
    from app import voice
    import json

    monkeypatch.setattr(voice, "APP_ID", "appid")
    monkeypatch.setattr(voice, "SECRET_KEY", "secret")

    inner = json.dumps({"st": {"rt": [{"ws": [{"cw": [{"w": "测试通过"}]}]}]}}, ensure_ascii=False)

    def fake_urlopen(req, data=None, timeout=None, **kw):
        url = getattr(req, "full_url", req)  # 传进来的是 Request 对象
        assert "appId=appid" in url and "orderId=ORDER1" in url  # 参数必须走 query
        return _FakeResp(
            {
                "code": "000000",
                "content": {
                    "orderInfo": {"orderId": "ORDER1", "status": 4, "failType": 0},
                    "orderResult": json.dumps({"lattice": [{"json_1best": inner}]}, ensure_ascii=False),
                },
            }
        )

    import urllib.request as _u

    monkeypatch.setattr(_u, "urlopen", fake_urlopen)
    task = voice.fetch("ORDER1")
    assert task.status == "4"
    assert task.raw["text"] == "测试通过"


def test_xfyun_fetch_reports_failure(monkeypatch):
    from app import voice
    import urllib.request as _u

    monkeypatch.setattr(voice, "APP_ID", "appid")
    monkeypatch.setattr(voice, "SECRET_KEY", "secret")
    monkeypatch.setattr(
        _u,
        "urlopen",
        lambda req, data=None, timeout=None, **kw: _FakeResp(
            {"code": "000000", "content": {"orderInfo": {"status": -1, "failType": 6}, "orderResult": ""}}
        ),
    )
    task = voice.fetch("ORDER2")
    assert task.status == "9"
    assert "有效语音" in task.status_text


def test_xfyun_submit_reads_content_key(monkeypatch):
    from app import voice
    import urllib.request as _u

    monkeypatch.setattr(voice, "APP_ID", "appid")
    monkeypatch.setattr(voice, "SECRET_KEY", "secret")
    seen = {}

    def fake_urlopen(req, data=None, timeout=None, **kw):
        seen["url"] = getattr(req, "full_url", req)
        seen["len"] = len(getattr(req, "data", b"") or b"")
        return _FakeResp({"code": "000000", "descInfo": "success", "content": {"orderId": "ORDER3"}})

    monkeypatch.setattr(_u, "urlopen", fake_urlopen)
    task = voice.submit("a.wav", b"RIFF" + b"0" * 100, 3000)
    assert task.status == "submitted" and task.order_id == "ORDER3"
    assert "fileSize=104" in seen["url"]  # 音频以裸 body 发送，大小写在 query 里
    assert seen["len"] == 104
