"""Hàng chờ tải: lấy job từ MongoDB (collection `jobs`), tải, upload HF, ghi tập vào phim."""
import logging
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument

from . import hf, movies
from .config import settings
from .db import db
from .downloader import DiskFull, download, friendly_error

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


def work_dir(job_id) -> Path:
    return Path(settings.download_dir) / str(job_id)


def process(job: dict):
    jid = job["_id"]
    movie = movies.get_movie(job["movie_id"])
    if not movie:
        raise ValueError("Phim của job này không còn trong database")
    work = work_dir(jid)
    last = [0.0]

    def progress(pct, phase):
        if time.monotonic() - last[0] > 1:
            last[0] = time.monotonic()
            _update(jid, progress=round(pct, 1), phase=phase)

    video = work / "video.mp4"
    ok = downloaded = False
    try:
        d = job.get("downloaded")
        if d and video.is_file():
            # Lần trước đã tải xong nhưng upload lỗi: chỉ upload lại, không tải lại
            log.info("Job %s đã có file từ lần trước, chỉ upload lại", jid)
            res = {"path": video, "title": d.get("title", ""), "duration": d.get("duration", 0),
                   "thumbnail": next(iter(work.glob("*.jpg")), None)}
        else:
            shutil.rmtree(work, ignore_errors=True)  # bỏ file dở dang của lần trước (nếu có)
            try:
                res = download(job["url"], work, progress)
            except DiskFull:
                # Thiếu chỗ: xoá file đang giữ cho các job upload lỗi rồi thử thêm 1 lần
                if not cleanup(drop_kept=True, skip=jid):
                    raise
                shutil.rmtree(work, ignore_errors=True)
                res = download(job["url"], work, progress)
            _update(jid, downloaded={"title": res["title"], "duration": res["duration"], "at": now()})
        downloaded = True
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
        ok = True
    finally:
        # Xong: xoá ngay (trừ khi KEEP_LOCAL=true). Lỗi lúc tải: xoá ngay (Thử lại sẽ tải lại từ đầu).
        # Lỗi lúc upload: giữ video.mp4 tối đa FAILED_KEEP_HOURS giờ để Thử lại chỉ cần upload lại.
        keep = settings.keep_local if ok else (downloaded and settings.failed_keep_hours > 0)
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
            if not ok:
                db().jobs.update_one({"_id": jid}, {"$unset": {"downloaded": ""}})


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


def cleanup(startup: bool = False, drop_kept: bool = False, skip=None) -> int:
    """Dọn thư mục tải không còn cần:
    - job đã xong / đã huỷ / không còn trong DB, hoặc job chưa tải xong (file dở dang sau khi tắt máy đột ngột);
    - file giữ lại của job upload lỗi quá FAILED_KEEP_HOURS giờ.
    startup=True: lúc khởi động, chưa có job nào chạy nên dọn cả thư mục của job đang chờ.
    drop_kept=True: ổ đĩa sắp đầy, xoá luôn file đang giữ cho Thử lại. skip: id job không được đụng tới."""
    root = Path(settings.download_dir)
    if not root.is_dir():
        return 0
    cutoff = time.time() - settings.failed_keep_hours * 3600
    removed = 0
    for d in root.iterdir():
        if not d.is_dir():
            continue
        try:
            oid = ObjectId(d.name)
        except InvalidId:
            continue  # không phải thư mục của job (vd cache)
        if oid == skip:
            continue
        job = db().jobs.find_one({"_id": oid}, {"status": 1, "downloaded": 1})
        status = job["status"] if job else None
        if status in RUNNING and not startup:
            continue  # đang chạy
        has_video = (d / "video.mp4").is_file() and job and job.get("downloaded")
        if has_video and status in ("failed", "queued") and settings.failed_keep_hours > 0 and not drop_kept:
            try:
                fresh = d.stat().st_mtime > cutoff
            except OSError:
                fresh = False
            if fresh:
                continue  # giữ cho Thử lại
        if status == "done" and settings.keep_local:
            continue
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
        if job:
            db().jobs.update_one({"_id": oid}, {"$unset": {"downloaded": ""}})
        log.info("Đã dọn thư mục tải %s", d.name)
    return removed


def _cleanup_loop(stop: threading.Event):
    while not stop.wait(1800):  # 30 phút 1 lần
        try:
            cleanup()
        except Exception:
            log.exception("Dọn thư mục tải lỗi")


_stop = threading.Event()


def start():
    # Job đang chạy dở khi tắt máy thì đưa lại vào hàng chờ
    db().jobs.update_many({"status": {"$in": list(RUNNING)}},
                          {"$set": {"status": "queued", "phase": "Chờ chạy lại sau khi khởi động lại"}})
    try:
        n = cleanup(startup=True)
        if n:
            log.info("Khởi động: đã dọn %s thư mục tải cũ", n)
        hf.trim_cache()
    except Exception:
        log.exception("Dọn thư mục tải lúc khởi động lỗi")
    threading.Thread(target=_cleanup_loop, args=(_stop,), name="cleanup", daemon=True).start()
    for i in range(max(1, settings.workers)):
        threading.Thread(target=loop, args=(_stop,), name=f"worker-{i}", daemon=True).start()


def stop():
    _stop.set()
