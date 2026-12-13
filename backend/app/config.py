"""运行配置：数据库地址、JWT 密钥与有效期、静态资源目录。"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR.parent / "data"

DEFAULT_DB_URL = f"sqlite:///{(DATA_DIR / 'platform.db').as_posix()}"
DB_URL = os.getenv("PLATFORM_DB_URL", DEFAULT_DB_URL)

SECRET_KEY = os.getenv("PLATFORM_SECRET", "dev-secret-change-me-in-production")
ALGORITHM = "HS256"
TOKEN_TTL_MINUTES = int(os.getenv("PLATFORM_TOKEN_TTL", "480"))

# 在线统计窗口：最近 5 分钟内有请求即视为在线
ONLINE_WINDOW_SECONDS = 300
