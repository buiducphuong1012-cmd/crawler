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
    workers: int = 1
    max_height: int = 1080
    ytdlp_cookies: str = ""  # đường dẫn cookies.txt (cần cho video Facebook riêng tư / nhóm kín)
    keep_local: bool = False  # giữ file sau khi upload (để kiểm tra)


settings = Settings()
