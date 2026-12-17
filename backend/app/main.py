"""FastAPI 应用组装：路由、静态前端、启动时建表与写入初始数据。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import DB_URL, STATIC_DIR
from .db import Base, configure
from .routers import (
    auth,
    chat,
    coding,
    competitions,
    courses,
    files,
    multimodal,
    resources,
    system,
    teaching,
    train,
    users,
    voice,
)
from .seed import seed_all


def create_app(db_url: str | None = None, seed: bool = True) -> FastAPI:
    session_factory = configure(db_url or DB_URL)

    app = FastAPI(
        title="大模型教学平台",
        description="用户管理 / 竞赛平台 / 课程平台后端接口",
        version="0.1.0",
    )

    Base.metadata.create_all(bind=session_factory.kw["bind"])

    if seed:
        with session_factory() as db:
            seed_all(db)

    @app.middleware("http")
    async def no_cache_for_frontend(request, call_next):
        """开发与内网部署时避免前端资源被浏览器长期缓存。"""
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/static") or path in ("/", "/login"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(system.router)
    app.include_router(resources.router)
    app.include_router(courses.router)
    app.include_router(competitions.router)
    app.include_router(competitions.teams_router)
    app.include_router(chat.router)
    app.include_router(files.router)
    app.include_router(voice.router)
    app.include_router(multimodal.router)
    app.include_router(train.router)
    app.include_router(teaching.router)
    app.include_router(coding.router)

    @app.get("/api/health", tags=["系统监控"])
    def health() -> dict:
        return {"status": "ok", "service": "llm-teaching-platform"}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/login", include_in_schema=False)
        def login_page() -> FileResponse:
            return FileResponse(STATIC_DIR / "login.html")

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon() -> RedirectResponse:
            return RedirectResponse("/static/img/logo.svg")

    return app


# 启动方式：uv run uvicorn app.main:create_app --factory
