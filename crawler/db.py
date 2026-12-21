from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from .config import settings

_db = None


def db():
    global _db
    if _db is None:
        _db = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=8000, tz_aware=True)[settings.mongodb_db]
    return _db


def ensure_indexes():
    d = db()
    d.command("ping")
    d.movies.create_index("id", unique=True)
    d.movies.create_index("slug", unique=True)
    d.jobs.create_index([("status", ASCENDING), ("created_at", ASCENDING)])
    d.jobs.create_index([("created_at", DESCENDING)])


def next_id(name: str = "movies") -> int:
    c = db().counters.find_one_and_update({"_id": name}, {"$inc": {"seq": 1}}, upsert=True,
                                          return_document=ReturnDocument.AFTER)
    return c["seq"]
