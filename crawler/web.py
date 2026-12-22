"""Trang quản trị crawler: dán link video -> tải -> Hugging Face -> MongoDB.

    uvicorn crawler.web:app --port 3001      (chạy từ thư mục gốc repo)
"""
import logging
import secrets
import shutil
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, field_validator

from . import hf, movies, worker
from .config import settings
from .db import db, ensure_indexes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).resolve().parent / "static"


log = logging.getLogger("crawler.web")
state = {"db_ready": False, "db_error": "Đang kết nối MongoDB..."}


def _init_db():
    """Kết nối MongoDB ở nền, thử lại đến khi được. Trang web vẫn mở được để báo lỗi."""
    delay = 5
    while True:
        try:
            ensure_indexes()
            state.update(db_ready=True, db_error="")
            log.info("Đã kết nối MongoDB, bật worker")
            worker.start()
            return
        except Exception as e:
            state["db_error"] = f"Không kết nối được MongoDB: {str(e)[:300]}"
            log.error("%s. Thử lại sau %ss", state["db_error"], delay)
            time.sleep(delay)
            delay = min(delay * 2, 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(settings.download_dir).mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_init_db, name="db-init", daemon=True).start()
    yield
    worker.stop()


app = FastAPI(title="Phim3D Crawler", lifespan=lifespan, docs_url=None, redoc_url=None)
basic = HTTPBasic(realm="Phim3D Crawler")


def auth(cred: HTTPBasicCredentials = Depends(basic)):
    if not settings.admin_password:
        raise HTTPException(503, "Chưa đặt ADMIN_PASSWORD trong .env")
    ok = secrets.compare_digest(cred.username.encode(), settings.admin_user.encode()) and \
        secrets.compare_digest(cred.password.encode(), settings.admin_password.encode())
    if not ok:
        raise HTTPException(401, "Sai tài khoản", headers={"WWW-Authenticate": 'Basic realm="Phim3D Crawler"'})


api = APIRouter(dependencies=[Depends(auth)])


@app.get("/health")
def health():
    if not state["db_ready"]:
        return JSONResponse({"ok": False, "error": state["db_error"]}, status_code=503)
    return {"ok": True}


@api.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@api.get("/api/status")
def status():
    base = {"hf_ready": hf.configured(), "bucket": settings.hf_bucket, "workers": settings.workers,
            "cookies": bool(settings.ytdlp_cookies and Path(settings.ytdlp_cookies).is_file())}
    if not state["db_ready"]:
        return {**base, "db_error": state["db_error"], "jobs": {}}
    counts = {d["_id"]: d["n"] for d in db().jobs.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    return {"hf_ready": hf.configured(), "bucket": settings.hf_bucket, "workers": settings.workers,
            "url_example": hf.url_for(f"{settings.hf_prefix}/1-ten-phim/phan-1/tap-1.mp4") if settings.hf_bucket else "",
            "cookies": bool(settings.ytdlp_cookies and Path(settings.ytdlp_cookies).is_file()), "jobs": counts,
            "queue_paused": worker.queue_paused()}


@api.get("/api/movies")
def list_movies(q: str = Query("", max_length=100)):
    return {"items": movies.list_movies(q)}


class MovieIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    origin_title: str = Field("", max_length=200)
    type: Literal["bo", "le", "3d", "hh"] = "bo"
    year: int = Field(datetime.now().year, ge=1900, le=2100)
    genres: list[str] = Field(default_factory=list, max_length=10)
    quality: Literal["HD", "4K", "3D", "SD"] = "HD"
    description: str = Field("", max_length=3000)
    poster_url: str = Field("", max_length=500)
    status: Literal["ongoing", "completed"] = "ongoing"
    schedule_days: list[int] = Field(default_factory=list, max_length=7)

    @field_validator("schedule_days")
    @classmethod
    def days_ok(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("schedule_days phải trong 0..6")
        return sorted(set(v))


@api.post("/api/movies", status_code=201)
def create_movie(body: MovieIn):
    data = body.model_dump()
    data["genres"] = [g.strip() for g in data["genres"] if g.strip()]
    return movies.create_movie(data)


class JobsIn(BaseModel):
    movie_id: int
    season: int = Field(1, ge=1, le=100)
    start_episode: int = Field(1, ge=1, le=5000)
    urls: list[str] = Field(min_length=1, max_length=100)
    sub: Literal["vietsub", "thuyetminh"] = "vietsub"

    @field_validator("urls")
    @classmethod
    def urls_ok(cls, v):
        v = [u.strip() for u in v if u.strip()]
        bad = [u for u in v if not u.startswith(("http://", "https://"))]
        if bad or not v:
            raise ValueError(f"Link không hợp lệ: {bad[:3]}")
        return v


@api.post("/api/jobs", status_code=201)
def create_jobs(body: JobsIn):
    m = movies.get_movie(body.movie_id)
    if not m:
        raise HTTPException(404, "Không tìm thấy phim")
    now = datetime.now(timezone.utc)
    docs = [{"url": u, "movie_id": m["id"], "movie_title": m["title"], "season": body.season,
             "episode": body.start_episode + i, "sub": body.sub, "status": "queued", "progress": 0,
             "phase": "Đang chờ", "attempts": 0, "error": "", "created_at": now, "updated_at": now}
            for i, u in enumerate(body.urls)]
    db().jobs.insert_many(docs)
    return {"created": len(docs)}


def _job_out(j: dict) -> dict:
    # Có sẵn file video trên máy (job lỗi sau khi tải xong): Thử lại chỉ upload lại
    j["has_file"] = bool(j.get("downloaded")) and j.get("status") != "done" and \
        (worker.work_dir(j["_id"]) / "video.mp4").is_file()
    j.pop("downloaded", None)
    j["id"] = str(j.pop("_id"))
    for k in ("created_at", "updated_at", "started_at", "finished_at", "files_cleaned_at"):
        if isinstance(j.get(k), datetime):
            j[k] = j[k].isoformat()
    return j


@api.get("/api/jobs")
def list_jobs(limit: int = Query(100, ge=1, le=500)):
    return {"items": [_job_out(j) for j in db().jobs.find().sort("created_at", -1).limit(limit)]}


def _oid(job_id: str) -> ObjectId:
    try:
        return ObjectId(job_id)
    except InvalidId:
        raise HTTPException(404, "Không tìm thấy job")


@api.post("/api/jobs/{job_id}/retry")
def retry(job_id: str):
    j = db().jobs.find_one({"_id": _oid(job_id)}, {"downloaded": 1, "conflict": 1})
    if j and j.get("conflict"):  # admin đã đổi một tập khác sang đúng số tập của job này, thử lại sẽ thay mất tập đó
        raise HTTPException(409, j["conflict"])
    has_file = bool(j and j.get("downloaded") and (worker.work_dir(j["_id"]) / "video.mp4").is_file())
    r = db().jobs.update_one({"_id": _oid(job_id), "status": {"$in": ["failed", "cancelled"]}},
                             {"$set": {"status": "queued", "progress": 0, "error": "",
                                       "phase": "Đang chờ (đã có file, chỉ upload lại)" if has_file else "Đang chờ",
                                       "updated_at": datetime.now(timezone.utc)}})
    if not r.modified_count:
        raise HTTPException(409, "Chỉ thử lại được job lỗi hoặc đã huỷ")
    return {"ok": True, "upload_only": has_file}


@api.post("/api/jobs/{job_id}/cancel")
def cancel(job_id: str):
    oid = _oid(job_id)
    r = db().jobs.update_one({"_id": oid, "status": {"$in": ["queued", "paused"]}},
                             {"$set": {"status": "cancelled", "phase": "Đã huỷ", "updated_at": datetime.now(timezone.utc)}})
    if not r.modified_count:
        raise HTTPException(409, "Chỉ huỷ được job đang chờ hoặc đang tạm dừng")
    shutil.rmtree(worker.work_dir(oid), ignore_errors=True)  # xoá phần đã tải
    db().jobs.update_one({"_id": oid}, {"$unset": {"downloaded": ""}})
    return {"ok": True}


@api.post("/api/jobs/{job_id}/pause")
def pause(job_id: str):
    """Job đang chờ: tạm dừng ngay. Job đang tải: dừng trong vòng vài giây, giữ phần đã tải."""
    oid, t = _oid(job_id), datetime.now(timezone.utc)
    if db().jobs.update_one({"_id": oid, "status": "queued"},
                            {"$set": {"status": "paused", "phase": "Tạm dừng (chưa tải)", "updated_at": t}}).modified_count:
        return {"ok": True, "status": "paused"}
    if db().jobs.update_one({"_id": oid, "status": "downloading"},
                            {"$set": {"pause_requested": True, "phase": "Đang tạm dừng...", "updated_at": t}}).modified_count:
        return {"ok": True, "status": "pausing"}
    raise HTTPException(409, "Chỉ tạm dừng được job đang chờ hoặc đang tải (job đang upload thì chờ xong)")


@api.post("/api/jobs/{job_id}/resume")
def resume(job_id: str):
    r = db().jobs.update_one({"_id": _oid(job_id), "status": "paused"},
                             {"$set": {"status": "queued", "phase": "Chờ tải tiếp", "updated_at": datetime.now(timezone.utc)}})
    if not r.modified_count:
        raise HTTPException(409, "Job này không ở trạng thái tạm dừng")
    return {"ok": True}


class QueueIn(BaseModel):
    paused: bool


@api.post("/api/queue")
def set_queue(body: QueueIn):
    """Tạm dừng / chạy lại cả hàng chờ: khi tạm dừng, worker không nhận job mới (job đang tải vẫn chạy tiếp,
    muốn dừng job đó thì bấm Tạm dừng ở job)."""
    worker.set_queue_paused(body.paused)
    return {"ok": True, "paused": body.paused}


app.include_router(api)
