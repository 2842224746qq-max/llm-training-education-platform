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

# ---------------------------- LLaMA Factory（大模型开发平台） ----------------------------
# 第三方代码放在项目内 third_party/llamafactory（来源与版本见该目录的同级 README），
# 路径全部相对项目根目录解析，整个项目拷到别的机器也能直接用。
PROJECT_ROOT = BASE_DIR.parent.parent
LF_HOME = Path(os.getenv("PLATFORM_LF_HOME", str(PROJECT_ROOT / "third_party" / "llamafactory")))
LF_VENV = Path(os.getenv("PLATFORM_LF_VENV", str(LF_HOME / ".venv")))
LF_CLI = Path(os.getenv("PLATFORM_LF_CLI", str(LF_VENV / "bin" / "llamafactory-cli")))
LF_RUNS_DIR = Path(os.getenv("PLATFORM_LF_RUNS", str(PROJECT_ROOT / "runs")))
LF_MODEL_DIRS = [
    Path(item.strip())
    for item in os.getenv("PLATFORM_LF_MODEL_DIRS", "/model/ModelScope,/model/HuggingFace").split(",")
    if item.strip()
]
# 界面里直接给出的几个基座模型（按需增删，改这一行就行）；默认不扫全盘
LF_MODEL_PRESETS = [
    item.strip()
    for item in os.getenv(
        "PLATFORM_LF_MODEL_PRESETS",
        "/model/ModelScope/Qwen/Qwen2.5-0.5B-Instruct,"
        "/model/ModelScope/Qwen/Qwen2.5-3B-Instruct,"
        "/model/ModelScope/Qwen/Qwen2.5-7B-Instruct,"
        "/model/ModelScope/Qwen/Qwen3-4B,"
        "/model/ModelScope/Qwen/Qwen3-8B,"
        "/model/ModelScope/LLM-Research/Meta-Llama-3.1-8B-Instruct",
    ).split(",")
    if item.strip()
]
# 想看模型盘里还有什么，把它设成 1（代价是每次扫描要遍历几十个组织目录）
LF_SCAN_MODELS = os.getenv("PLATFORM_LF_SCAN_MODELS", "0") in ("1", "true", "True")
# 微调后的模型用 OpenAI 兼容接口提供服务，只监听回环，由平台转发
LF_SERVE_PORT = int(os.getenv("PLATFORM_LF_SERVE_PORT", "8860"))

# ---------------------------- 本地大模型（默认对话后端） ----------------------------
# 服务器模型盘里已有 Qwen 系权重，不需要下载；换模型只改这几项
LOCAL_LLM_ENABLED = os.getenv("PLATFORM_LOCAL_ENABLED", "1") not in ("0", "false", "False")
LOCAL_LLM_MODEL_PATH = os.getenv(
    "PLATFORM_LOCAL_MODEL", "/model/ModelScope/Qwen/Qwen2.5-3B-Instruct"
)
LOCAL_LLM_MODEL_NAME = os.getenv("PLATFORM_LOCAL_MODEL_NAME", "qwen2.5-3b-instruct")
LOCAL_LLM_TEMPLATE = os.getenv("PLATFORM_LOCAL_TEMPLATE", "qwen")
LOCAL_LLM_PORT = int(os.getenv("PLATFORM_LOCAL_PORT", "8861"))
# 本地模型加载要十几秒，首次对话没加载完时先降级到云端/演示引擎
LOCAL_LLM_WAIT = float(os.getenv("PLATFORM_LOCAL_WAIT", "0"))

# ---------------------------- 在线编程（代码跑在 Docker 沙箱里） ----------------------------
# 沙箱服务在没有 GPU 的机器上，平台通过本机 SSH 隧道访问（supervisor 的 code-tunnel）
SANDBOX_URL = os.getenv("PLATFORM_SANDBOX_URL", "http://127.0.0.1:8901").rstrip("/")
SANDBOX_TOKEN = os.getenv("PLATFORM_SANDBOX_TOKEN", "")
SANDBOX_TIMEOUT = int(os.getenv("PLATFORM_SANDBOX_TIMEOUT", "10"))
