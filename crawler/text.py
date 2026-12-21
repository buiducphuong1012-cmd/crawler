import re
import unicodedata


def no_accent(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "").replace("đ", "d").replace("Đ", "D")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip().lower()


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", no_accent(s)).strip("-")


def search_text(doc: dict) -> str:
    return no_accent(" ".join([doc.get("title", ""), doc.get("origin_title", ""), " ".join(doc.get("genres", []))]))
