@echo off
REM Chay crawler Phim3D tren Windows khong can Docker (can ffmpeg: winget install ffmpeg)
cd /d "%~dp0"
if not exist .env (
  echo Chua co .env. Copy .env.example thanh .env roi dien.
  pause
  exit /b 1
)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
echo Mo trinh duyet: http://localhost:3001
uvicorn crawler.web:app --host 127.0.0.1 --port 3001
pause
