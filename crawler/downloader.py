"""Tải video bằng yt-dlp, rồi chuẩn hoá thành MP4 phát được trên web (faststart)."""
import subprocess
from collections.abc import Callable
from pathlib import Path

import yt_dlp

from .config import settings

FRIENDLY = [
    ("login", "Video yêu cầu đăng nhập. Thêm file cookies Facebook (YTDLP_COOKIES) rồi thử lại."),
    ("private", "Video riêng tư hoặc trong nhóm kín. Cần file cookies của tài khoản xem được video."),
    ("unsupported url", "Link không được hỗ trợ. Hãy dán link trực tiếp tới video."),
    ("404", "Không tìm thấy video (link sai hoặc video đã bị xoá)."),
    ("ffmpeg", "Lỗi FFmpeg khi ghép/chuyển video."),
]


def friendly_error(e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    for key, text in FRIENDLY:
        if key in low:
            return f"{text} ({msg[:200]})"
    return msg[:500]


def download(url: str, workdir: Path, on_progress: Callable[[float, str], None]) -> dict:
    """Trả về {path, title, duration, thumbnail}. on_progress(phần trăm 0-100, mô tả)."""
    workdir.mkdir(parents=True, exist_ok=True)

    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pct = d.get("downloaded_bytes", 0) * 100 / total if total else 0
            on_progress(min(pct, 99), f"Đang tải {pct:.0f}%")
        elif d["status"] == "finished":
            on_progress(99, "Đang ghép hình và tiếng")

    h = settings.max_height
    opts = {
        "format": "bv*+ba/b",
        "format_sort": [f"res:{h}", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"],
        "merge_output_format": "mp4",
        "outtmpl": str(workdir / "source.%(ext)s"),
        "writethumbnail": True,
        "postprocessors": [{"key": "FFmpegThumbnailsConvertor", "format": "jpg"}],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "progress_hooks": [hook],
    }
    if settings.ytdlp_cookies and Path(settings.ytdlp_cookies).is_file():
        opts["cookiefile"] = settings.ytdlp_cookies
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    src = next((p for p in workdir.glob("source.*") if p.suffix.lower() not in (".jpg", ".part", ".ytdl")), None)
    if not src:
        raise RuntimeError("Tải xong nhưng không thấy file video")

    on_progress(99, "Đang tối ưu MP4 cho web")
    out = workdir / "video.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                    "-c", "copy", "-movflags", "+faststart", str(out)], check=True, capture_output=True)
    src.unlink(missing_ok=True)
    thumb = next(iter(workdir.glob("*.jpg")), None)
    return {"path": out, "title": info.get("title") or "", "duration": info.get("duration") or 0, "thumbnail": thumb}
