"""Upload file lên Hugging Face Storage Bucket."""
import logging
import shutil
import threading
from pathlib import Path
from urllib.parse import quote

from huggingface_hub import batch_bucket_files, constants

from .config import settings

log = logging.getLogger("crawler.hf")
_lock = threading.Lock()
_active = 0  # số lần upload đang chạy (chỉ dọn cache khi không còn upload nào)


def configured() -> bool:
    return bool(settings.hf_token and settings.hf_bucket)


def url_for(remote_path: str) -> str:
    return settings.hf_url_template.format(bucket=settings.hf_bucket, path=quote(remote_path))


def _dir_mb(p: Path) -> float:
    total = 0
    for f in p.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total / 1024 / 1024


def trim_cache():
    """Thư viện xet ghi cache tạm (shard, staging) vào HF_XET_CACHE, không tự dọn. Quá HF_CACHE_MAX_MB thì xoá."""
    cache = Path(getattr(constants, "HF_XET_CACHE", Path(constants.HF_HOME) / "xet"))
    if not cache.is_dir():
        return
    size = _dir_mb(cache)
    if size > settings.hf_cache_max_mb:
        shutil.rmtree(cache, ignore_errors=True)
        log.info("Đã xoá cache upload HF %s (%.0f MB)", cache, size)


def upload(files: list[tuple[Path, str]]) -> list[str]:
    """files = [(file trên máy, đường dẫn trong bucket)] -> danh sách link công khai.
    Truyền đường dẫn file (không đọc file vào RAM): thư viện đọc từ ổ đĩa theo từng khối nhỏ rồi gửi đi."""
    global _active
    if not configured():
        raise RuntimeError("Chưa cấu hình HF_TOKEN và HF_BUCKET trong .env")
    with _lock:
        _active += 1
    try:
        batch_bucket_files(settings.hf_bucket, add=[(str(p), r) for p, r in files], token=settings.hf_token)
    finally:
        with _lock:
            _active -= 1
            if _active == 0:
                try:
                    trim_cache()
                except Exception:
                    log.exception("Dọn cache upload HF lỗi")
    return [url_for(r) for _, r in files]
