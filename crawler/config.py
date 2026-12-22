"""Cấu hình crawler. Đọc file .env ở thư mục gốc repo (biến môi trường của hệ thống được ưu tiên hơn)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    mongodb_uri: str
    mongodb_db: str = "film3d"
    port: int = 3001

    # Đăng nhập trang quản trị crawler
    admin_user: str = "admin"
    admin_password: str = ""

    # Hugging Face Storage Bucket
    hf_token: str = ""
    hf_bucket: str = ""  # vd: funne1012/web3d
    hf_url_template: str = "https://huggingface.co/buckets/{bucket}/resolve/{path}"
    hf_prefix: str = "phim"

    # Tải video
    download_dir: str = str(ROOT / "downloads")
    workers: int = 1  # số job tải cùng lúc. Nên để 1: mỗi job cần RAM + ổ đĩa gấp ~2 lần dung lượng video
    max_height: int = 1080
    ytdlp_cookies: str = ""  # đường dẫn cookies.txt (cần cho video Facebook riêng tư / nhóm kín)
    keep_local: bool = False  # giữ file sau khi upload thành công (chỉ để kiểm tra, tốn ổ đĩa)
    fragment_threads: int = 2  # số luồng tải song song của yt-dlp (nhiều hơn = nhanh hơn nhưng tốn RAM)

    # Ổ đĩa
    min_free_gb: float = 3  # còn ít hơn số GB này thì không bắt đầu tải (job báo lỗi, bấm Thử lại sau khi dọn ổ)
    # Job lỗi / tạm dừng giữ file đã tải để Thử lại không phải tải lại. Quá số ngày này không động tới thì tự xoá file
    # (0 = không bao giờ tự xoá). Khi ổ sắp đầy, file của job lỗi bị xoá trước để lấy chỗ.
    cleanup_days: float = 7
    # Cache tạm của thư viện upload Hugging Face (xet). Vượt quá số MB này thì xoá sau mỗi lần upload.
    hf_cache_max_mb: int = 512


settings = Settings()
