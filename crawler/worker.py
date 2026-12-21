"""Hàng chờ tải: lấy job từ MongoDB (collection `jobs`), tải, upload HF, ghi tập vào phim."""
import logging
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from pymongo import ReturnDocument

from . import hf, movies
from .config import settings
from .db import db
from .downloader import download, friendly_error

log = logging.getLogger("crawler.worker")
RUNNING = ("downloading", "uploading")


def now():
    return datetime.now(timezone.utc)


def _update(job_id, **fields):
    db().jobs.update_one({"_id": job_id}, {"$set": {**fields, "updated_at": now()}})


def _claim():
    return db().jobs.find_one_and_update(
        {"status": "queued"},
        {"$set": {"status": "downloading", "progress": 0, "phase": "Bắt đầu", "started_at": now(), "updated_at": now()},
         "$inc": {"attempts": 1}},
        sort=[("created_at", 1)], return_document=ReturnDocument.AFTER)


def process(job: dict):
    jid = job["_id"]
    movie = movies.get_movie(job["movie_id"])
    if not movie:
        raise ValueError("Phim của job này không còn trong database")
    work = Path(settings.download_dir) / str(jid)
    last = [0.0]

    def progress(pct, phase):
        if time.monotonic() - last[0] > 1:
            last[0] = time.monotonic()
            _update(jid, progress=round(pct, 1), phase=phase)

    try:
        res = download(job["url"], work, progress)
        _update(jid, status="uploading", progress=100, phase="Đang upload lên Hugging Face", source_title=res["title"])
        base = f"{settings.hf_prefix}/{movie['id']}-{movie['slug']}"
        remote = f"{base}/phan-{job['season']}/tap-{job['episode']}.mp4"
        files = [(res["path"], remote)]
        if res["thumbnail"] and not movie.get("poster_url"):
            files.append((res["thumbnail"], f"{base}/poster.jpg"))
        urls = hf.upload(files)
        if len(urls) > 1:
            movies.set_poster_if_missing(movie["id"], urls[1])
        name = job.get("episode_name") or ("FULL" if movie.get("type") == "le" else f"Tập {job['episode']}")
        is_new = movies.set_episode(movie["id"], job["season"], {
            "number": job["episode"], "name": name, "duration_min": max(1, round(res["duration"] / 60)) if res["duration"] else 0,
            "video_url": urls[0], "source": "HF", "sub": job.get("sub", "vietsub"), "hf_path": remote,
            "origin_url": job["url"],
        })
        notified = movies.notify_followers(movie, job["season"], job["episode"], name) if is_new else 0
        _update(jid, status="done", phase="Xong" + (f", đã báo {notified} người theo dõi" if notified else ""),
                video_url=urls[0], error="", finished_at=now())
    finally:
        if not settings.keep_local:
            shutil.rmtree(work, ignore_errors=True)


def loop(stop: threading.Event):
    while not stop.is_set():
        try:
            job = _claim()
        except Exception:
            log.exception("Không lấy được job (MongoDB?)")
            stop.wait(10)
            continue
        if not job:
            stop.wait(3)
            continue
        log.info("Job %s: %s", job["_id"], job["url"])
        try:
            process(job)
        except Exception as e:
            log.exception("Job %s lỗi", job["_id"])
            _update(job["_id"], status="failed", error=friendly_error(e), phase="Lỗi")


_stop = threading.Event()


def start():
    # Job đang chạy dở khi tắt máy thì đưa lại vào hàng chờ
    db().jobs.update_many({"status": {"$in": list(RUNNING)}},
                          {"$set": {"status": "queued", "phase": "Chờ chạy lại sau khi khởi động lại"}})
    for i in range(max(1, settings.workers)):
        threading.Thread(target=loop, args=(_stop,), name=f"worker-{i}", daemon=True).start()


def stop():
    _stop.set()
