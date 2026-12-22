"""Đọc/ghi phim trong MongoDB theo đúng cấu trúc mà web phim đang đọc.

Một phim (collection `movies`):
    id:int, slug, title, origin_title, type: bo|le|3d|hh, year, genres[], quality, rating,
    description, poster_url, banner_url, status: ongoing|completed, views, likes,
    schedule_days[0..6] (0 = Thứ 2), next_season, search_text, created_at, updated_at,
    seasons[{number, release_date 'YYYY-MM-DD', episodes[{number, name, duration_min,
             video_url, source, sub: vietsub|thuyetminh, hf_path, origin_url}]}]
"""
from datetime import date, datetime, timezone

from pymongo.errors import DuplicateKeyError

from .db import db, next_id, sync_counter
from .text import search_text, slugify


def list_movies(q: str = "", limit: int = 50) -> list[dict]:
    from .text import no_accent
    import re
    match = {"search_text": {"$regex": re.escape(no_accent(q))}} if q.strip() else {}
    cur = db().movies.find(match, {"_id": 0, "id": 1, "title": 1, "type": 1, "year": 1, "poster_url": 1,
                                   "seasons.number": 1, "seasons.episodes.number": 1}).sort("updated_at", -1).limit(limit)
    out = []
    for m in cur:
        seasons = [{"number": s["number"], "episodes": sorted(e["number"] for e in s.get("episodes", []))}
                   for s in m.pop("seasons", [])]
        out.append({**m, "seasons": sorted(seasons, key=lambda s: s["number"])})
    return out


def _insert_movie(data: dict) -> dict:
    now = datetime.now(timezone.utc)
    mid = next_id()
    slug = slugify(data.get("slug") or data["title"]) or f"phim-{mid}"
    if db().movies.find_one({"slug": slug}):
        slug = f"{slug}-{mid}"
    doc = {"views": 0, "likes": 0, "rating": 0, "genres": [], "seasons": [], "schedule_days": [],
           "status": "ongoing", "quality": "HD", "next_season": None, "poster_url": "", "banner_url": "",
           "origin_title": "", "description": "", **data,
           "id": mid, "slug": slug, "created_at": now, "updated_at": now}
    doc["search_text"] = search_text(doc)
    db().movies.insert_one(doc)
    doc.pop("_id", None)
    return doc


def create_movie(data: dict) -> dict:
    """Thêm phim mới. Nếu id hoặc slug vừa bị trùng thì lấy số khác và thử lại."""
    for attempt in range(5):
        try:
            return _insert_movie(data)
        except DuplicateKeyError as e:
            key = (e.details or {}).get("keyPattern", {})
            if attempt == 4 or not ({"id", "slug"} & set(key)):
                raise
            if "id" in key:
                sync_counter()  # bộ đếm thấp hơn id đang có: kéo lên rồi thử lại
            # trùng slug (2 người thêm cùng lúc): lần sau _insert_movie tự thêm đuôi -id


def get_movie(movie_id: int) -> dict | None:
    return db().movies.find_one({"id": movie_id}, {"_id": 0})


def set_episode(movie_id: int, season: int, episode: dict) -> bool:
    """Thêm hoặc thay 1 tập. Trả về True nếu là tập mới. Ghi có điều kiện để 2 worker không đè nhau."""
    for _ in range(10):
        m = db().movies.find_one({"id": movie_id}, {"seasons": 1, "updated_at": 1})
        if not m:
            raise ValueError(f"Không còn phim id {movie_id}")
        seasons = m.get("seasons", [])
        s = next((x for x in seasons if x["number"] == season), None)
        if s is None:
            s = {"number": season, "release_date": date.today().isoformat(), "episodes": []}
            seasons.append(s)
        old = next((e for e in s.get("episodes", []) if e["number"] == episode["number"]), None)
        is_new = old is None
        if old:  # tải lại tập đã có: giữ tên và trạng thái tạm ẩn mà trang admin đã đặt
            episode = {**episode, **{k: old[k] for k in ("name", "hidden") if k in old}}
        eps = [e for e in s.get("episodes", []) if e["number"] != episode["number"]] + [episode]
        s["episodes"] = sorted(eps, key=lambda e: e["number"])
        seasons.sort(key=lambda x: x["number"])
        r = db().movies.update_one({"id": movie_id, "updated_at": m.get("updated_at")},
                                   {"$set": {"seasons": seasons, "updated_at": datetime.now(timezone.utc)}})
        if r.modified_count:
            return is_new
    raise RuntimeError("Không ghi được tập vào MongoDB (bị ghi đồng thời quá nhiều lần)")


def hf_path_for(movie: dict, base: str, season: int, episode: int, job_id) -> str:
    """Đường dẫn trên Hugging Face cho tập sắp upload. Trang admin đổi số tập thì file cũ vẫn mang số cũ, nên
    nếu đường dẫn bình thường đang là video của một tập khác thì dùng tên khác, không ghi đè."""
    path = f"{base}/phan-{season}/tap-{episode}.mp4"
    taken = any(e.get("hf_path") == path and (s["number"], e["number"]) != (season, episode)
                for s in movie.get("seasons", []) for e in s.get("episodes", []))
    return f"{base}/phan-{season}/tap-{episode}-{job_id}.mp4" if taken else path


def set_poster_if_missing(movie_id: int, url: str) -> None:
    db().movies.update_one({"id": movie_id, "$or": [{"poster_url": ""}, {"poster_url": None},
                                                    {"poster_url": {"$exists": False}}]},
                           {"$set": {"poster_url": url}})


def notify_followers(movie: dict, season: int, episode: int, name: str) -> int:
    """Tạo thông báo cho mọi tài khoản đang theo dõi phim (web phim đọc collection `notifications`)."""
    now = datetime.now(timezone.utc)
    docs = [{"user_id": u["_id"], "movie_id": movie["id"], "movie_slug": movie.get("slug", ""),
             "movie_title": movie.get("title", ""), "season": season, "episode": episode,
             "text": f"Đã có {name} (Phần {season})", "read": False, "created_at": now}
            for u in db().users.find({"follows": movie["id"]}, {"_id": 1})]
    if docs:
        db().notifications.insert_many(docs)
    return len(docs)
