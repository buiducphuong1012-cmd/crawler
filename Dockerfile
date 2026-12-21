# Crawler Phim3D (trang quản trị tải video Facebook -> Hugging Face -> MongoDB).
# Build: docker build -t phim3d-crawler .
FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=3001 DOWNLOAD_DIR=/work HF_XET_CACHE=/work/.hf-xet
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY crawler/ /app/crawler/
RUN useradd --create-home app && mkdir -p /work && chown -R app /app /work
USER app

EXPOSE 3001
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','3001'),timeout=4)"
CMD ["sh", "-c", "exec uvicorn crawler.web:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
