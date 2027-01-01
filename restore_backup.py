"""Puts documents from a backup file back into MongoDB. It only adds what is missing and never changes or deletes anything.

    python restore_backup.py saatchi-backup-2027-01-01-2100.json.gz            shows what is missing
    python restore_backup.py saatchi-backup-2027-01-01-2100.json.gz --write    puts it back

Uses MONGODB_URI from .env. --db other_name writes into another database, to look at a backup without touching the real one.
"""
import argparse
from pathlib import Path

from pymongo import MongoClient

from app import backup, config, storage


def restore(file: bytes, db, write: bool) -> dict:
    """{collection: (documents in the backup, missing in the database)}"""
    result = {}
    for name, docs in backup.read(file)["collections"].items():
        there = {d["_id"] for d in db[name].find({}, {"_id": 1})}
        missing = [d for d in docs if d["_id"] not in there]
        if write:
            for doc in missing:
                db[name].update_one({"_id": doc["_id"]}, {"$setOnInsert": {k: v for k, v in doc.items() if k != "_id"}}, upsert=True)
        result[name] = len(docs), len(missing)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--db", default=storage.DB_NAME)
    args = parser.parse_args()
    if not config.MONGODB_URI:
        raise SystemExit("MONGODB_URI is missing in .env")
    for name, (count, missing) in restore(args.file.read_bytes(), MongoClient(config.MONGODB_URI)[args.db], args.write).items():
        print(f"{name}: {count} in the backup, {missing} {'put back' if args.write else 'missing in the database'}")
    if not args.write:
        print("Nothing was changed. Add --write to put them back.")
