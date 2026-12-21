"""Upload file lên Hugging Face Storage Bucket."""
from pathlib import Path
from urllib.parse import quote

from huggingface_hub import batch_bucket_files

from .config import settings


def configured() -> bool:
    return bool(settings.hf_token and settings.hf_bucket)


def url_for(remote_path: str) -> str:
    return settings.hf_url_template.format(bucket=settings.hf_bucket, path=quote(remote_path))


def upload(files: list[tuple[Path, str]]) -> list[str]:
    """files = [(file trên máy, đường dẫn trong bucket)] -> danh sách link công khai."""
    if not configured():
        raise RuntimeError("Chưa cấu hình HF_TOKEN và HF_BUCKET trong .env")
    batch_bucket_files(settings.hf_bucket, add=[(str(p), r) for p, r in files], token=settings.hf_token)
    return [url_for(r) for _, r in files]
