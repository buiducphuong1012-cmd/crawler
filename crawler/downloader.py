"""Tải video bằng yt-dlp, rồi chuẩn hoá thành MP4 phát được trên web (faststart)."""
import shutil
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
    ("no space left", "Ổ đĩa đầy. Dọn ổ đĩa (xem README, mục Tiết kiệm RAM và ổ đĩa) rồi bấm Thử lại."),
    ("ffmpeg", "Lỗi FFmpeg khi ghép/chuyển video."),
]


class DiskFull(RuntimeError):
    """Không đủ chỗ trống trên ổ đĩa để tải video."""


def free_gb(path: Path) -> float:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 1024 ** 3


def check_disk(path: Path, need_gb: float = 0):
    """Báo lỗi nếu ổ đĩa còn ít hơn MIN_FREE_GB + need_gb."""
    free = free_gb(path)
    need = settings.min_free_gb + need_gb
    if free < need:
        raise DiskFull(f"Ổ đĩa chỉ còn {free:.1f} GB trống, cần ít nhất {need:.1f} GB để tải video này. "
                       "Dọn ổ đĩa (xem README, mục Tiết kiệm RAM và ổ đĩa) rồi bấm Thử lại.")


def _estimate_gb(info: dict) -> float:
    """Ước lượng dung lượng video (GB) từ thông tin yt-dlp, 0 nếu không biết."""
    fmts = info.get("requested_formats") or [info]
    total = 0
    for f in fmts:
        size = f.get("filesize") or f.get("filesize_approx")
        if not size and f.get("tbr") and info.get("duration"):
            size = f["tbr"] * 1000 / 8 * info["duration"]  # tbr tính bằng kbit/s
        total += size or 0
    return total / 1024 ** 3


class Paused(Exception):
    """Người dùng bấm tạm dừng: dừng tải, giữ file .part để lần sau tải tiếp."""


def friendly_error(e: Exception) -> str:
    msg = str(e)
    low = msg.lower()
    for key, text in FRIENDLY:
        if key in low:
            return f"{text} ({msg[:200]})"
    return msg[:500]


def download(url: str, workdir: Path, on_progress: Callable[[float, str], None]) -> dict:
    """Trả về {path, title, duration, thumbnail}. on_progress(phần trăm 0-100, mô tả).
    Ổ đĩa cần chỗ cho phần hình + phần tiếng + file ghép (khoảng 2 lần dung lượng video); phần hình và tiếng
    bị xoá ngay sau khi ghép, nên khi xong chỉ còn lại 1 file video.mp4 (và ảnh thumbnail).
    on_progress có thể raise Paused để dừng giữa chừng; gọi lại download() với cùng workdir sẽ tải tiếp
    từ phần đã có (yt-dlp giữ file .part)."""
    workdir.mkdir(parents=True, exist_ok=True)
    check_disk(workdir)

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
        "concurrent_fragment_downloads": max(1, settings.fragment_threads),
        "keepvideo": False,  # xoá file hình / tiếng riêng sau khi ghép
        "progress_hooks": [hook],
        "continuedl": True,  # tải tiếp file .part khi chạy lại sau tạm dừng
    }
    if settings.ytdlp_cookies and Path(settings.ytdlp_cookies).is_file():
        opts["cookiefile"] = settings.ytdlp_cookies
    with yt_dlp.YoutubeDL(opts) as ydl:
        # Lấy thông tin trước để biết dung lượng, đủ chỗ trống mới tải
        info = ydl.extract_info(url, download=False)
        size = _estimate_gb(info)
        if size:
            # phần hình + tiếng + file ghép tồn tại cùng lúc trong lúc ghép: cần ~2 lần dung lượng
            # (phần đã tải từ lần trước đã nằm sẵn trên ổ nên trừ ra)
            have = sum(f.stat().st_size for f in workdir.iterdir() if f.is_file()) / 1024 ** 3
            check_disk(workdir, max(0, size * 2 - have))
        info = ydl.process_ie_result(info, download=True)
    # stem == "source": bỏ qua phần hình / tiếng riêng (source.f137.mp4) còn sót từ lần tải dở trước
    src = next((p for p in workdir.glob("source.*")
                if p.stem == "source" and p.suffix.lower() not in (".jpg", ".part", ".ytdl", ".webp", ".png", ".temp")), None)
    if not src:
        raise RuntimeError("Tải xong nhưng không thấy file video")

    out = workdir / "video.mp4"
    if src.suffix.lower() == ".mp4" and info.get("requested_formats"):
        # yt-dlp đã ghép hình + tiếng bằng ffmpeg và tự thêm +faststart: chỉ đổi tên, không chép thêm bản nữa
        src.replace(out)
    else:
        on_progress(99, "Đang tối ưu MP4 cho web")
        check_disk(workdir, src.stat().st_size / 1024 ** 3)
        try:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                            "-c", "copy", "-movflags", "+faststart", str(out)], check=True, capture_output=True)
        finally:
            src.unlink(missing_ok=True)
    # Dọn mọi file tạm còn sót (.part, .ytdl, ảnh gốc chưa chuyển...), chỉ giữ video.mp4 và 1 ảnh jpg
    thumb = next(iter(workdir.glob("*.jpg")), None)
    for f in workdir.iterdir():
        if f.is_file() and f != out and f != thumb:
            f.unlink(missing_ok=True)
    return {"path": out, "title": info.get("title") or "", "duration": info.get("duration") or 0, "thumbnail": thumb}
