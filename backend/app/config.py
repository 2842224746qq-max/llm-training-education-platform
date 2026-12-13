"""运行配置：数据库地址、JWT 密钥与有效期、静态资源目录，以及 backend/.env 的加载。"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR.parent / "data"
ENV_FILE = BASE_DIR.parent / ".env"


def load_env() -> None:
    """读取 backend/.env（KEY=VALUE 每行一条），已存在的环境变量优先。

    放在 config 里是因为 storage / voice / tts 等模块都在 import 时读环境变量，
    必须保证它们被导入之前 .env 已经加载好。
    """
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

DEFAULT_DB_URL = f"sqlite:///{(DATA_DIR / 'platform.db').as_posix()}"
DB_URL = os.getenv("PLATFORM_DB_URL", DEFAULT_DB_URL)

SECRET_KEY = os.getenv("PLATFORM_SECRET", "dev-secret-change-me-in-production")
ALGORITHM = "HS256"
TOKEN_TTL_MINUTES = int(os.getenv("PLATFORM_TOKEN_TTL", "480"))

# 在线统计窗口：最近 5 分钟内有请求即视为在线
ONLINE_WINDOW_SECONDS = 300
