#!/usr/bin/env bash
# 大模型教学平台 —— 一键部署脚本（在服务器上跑）
#
#   bash deploy/install.sh            # 建环境 + 生成 backend/.env + 注册 supervisor
#   bash deploy/install.sh --no-supervisor   # 只准备环境，不装 supervisor 服务
#
# 前置：系统里有 uv（https://docs.astral.sh/uv/），LLaMA Factory 已放在
#       third_party/llamafactory（自带 .venv 或者脚本会帮你建）。
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UV="${UV_BIN:-$(command -v uv || echo /root/.local/bin/uv)}"
PORT="${PLATFORM_PORT:-7860}"

echo "== 项目目录: $PROJECT"

# ---------- 1. 平台自己的虚拟环境 ----------
if [ ! -x "$PROJECT/.venv/bin/python" ]; then
  echo "== 创建平台 venv"
  "$UV" venv --python 3.11 "$PROJECT/.venv"
fi
echo "== 安装平台依赖"
cd "$PROJECT" && "$UV" pip install --python "$PROJECT/.venv/bin/python" -e . --no-deps >/dev/null 2>&1 || true
"$UV" sync --quiet

# ---------- 2. LLaMA Factory 的虚拟环境 ----------
LF="$PROJECT/third_party/llamafactory"
if [ ! -x "$LF/.venv/bin/python" ]; then
  echo "== 创建 LLaMA Factory venv（要下 torch，几分钟）"
  "$UV" venv --python 3.11 "$LF/.venv"
  "$UV" pip install --python "$LF/.venv/bin/python" -e "$LF"
fi
"$LF/.venv/bin/llamafactory-cli" version >/dev/null && echo "== LLaMA Factory OK"

# ---------- 3. 配置文件 ----------
if [ ! -f "$PROJECT/backend/.env" ]; then
  echo "== 生成 backend/.env（从 deploy/platform.env.example）"
  cp "$PROJECT/deploy/platform.env.example" "$PROJECT/backend/.env"
  echo "   记得改 PLATFORM_SECRET，并按需填 PLATFORM_LOCAL_MODEL"
fi
mkdir -p "$PROJECT/runs" "$PROJECT/backend/data"

# ---------- 4. supervisor ----------
if [ "${1:-}" != "--no-supervisor" ]; then
  CONF=/etc/supervisor/conf.d/llm-platform.conf
  echo "== 写入 $CONF"
  sed "s|<%PROJECT%>|$PROJECT|g; s|--port 7860|--port $PORT|" \
    "$PROJECT/deploy/llm-platform.supervisor.conf" > "$CONF"
  if command -v supervisorctl >/dev/null; then
    supervisorctl -c /usr/supervisor/supervisord.conf reread || true
    supervisorctl -c /usr/supervisor/supervisord.conf update || true
    supervisorctl -c /usr/supervisor/supervisord.conf restart llm-platform || true
  fi
fi

echo
echo "== 完成：http://<服务器IP>:$PORT  （超级管理员 admin / admin123）"
echo "   训练产物：$PROJECT/runs/job-<id>/"
echo "   本地模型：$PROJECT/backend/.env 里的 PLATFORM_LOCAL_MODEL"
