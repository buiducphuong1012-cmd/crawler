#!/usr/bin/env bash
# Tự cài môi trường và chạy crawler Phim3D không cần Docker (Linux/macOS, Git Bash trên Windows).
#   ./start.sh     -> http://localhost:3001 (PORT trong .env)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PY=${PYTHON:-python3}
command -v "$PY" >/dev/null 2>&1 || PY=python
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Cần Python 3.10 trở lên."; exit 1; }
command -v ffmpeg >/dev/null 2>&1 || { echo "Cần cài ffmpeg (Ubuntu: sudo apt install ffmpeg; Windows: winget install ffmpeg)."; exit 1; }
[ -f .env ] || { echo "Chưa có .env. Copy .env.example thành .env rồi điền."; exit 1; }

if [ ! -d .venv ]; then
  echo ">> Tạo môi trường ảo .venv"
  "$PY" -m venv .venv
fi
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi

if ! cmp -s requirements.txt .venv/.installed 2>/dev/null; then
  echo ">> Cài thư viện"
  python -m pip install -q --upgrade pip
  python -m pip install -q -r requirements.txt
  cp requirements.txt .venv/.installed
fi

PORT=${PORT:-$( (grep -hsE '^PORT=' .env || true) | tail -1 | cut -d= -f2 | tr -d '\r')}
PORT=${PORT:-3001}
echo ">> Crawler chạy ở http://localhost:$PORT"
exec uvicorn crawler.web:app --host 0.0.0.0 --port "$PORT"
