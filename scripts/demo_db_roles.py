"""
demo_db_roles.py - proves the cloud database's role-based access policies
by attempting allowed and forbidden operations directly against
MongoDB Atlas, bypassing the Flask app entirely.

Usage:
    python scripts/demo_db_roles.py "<app user connection string>" ["<read-only user connection string>"]

Expected: the app user can read/write the readinglist database, but every
admin-style or out-of-scope action is BLOCKED by Atlas. The read-only user
can read but is BLOCKED from writing.
"""
import sys
from datetime import datetime, timezone

from pymongo import MongoClient
from pymongo.errors import OperationFailure

DB = "readinglist"


def attempt(label, action):
    """Run one database action and report whether Atlas allowed it."""
    try:
        action()
        print(f"  ALLOWED  {label}")
    except OperationFailure as exc:
        reason = "not authorized" if exc.code == 13 else exc.details.get("errmsg", str(exc))
        print(f"  BLOCKED  {label}   ({reason})")


def check_app_user(uri):
    print("\n=== App user (custom role: find/insert/update/remove/createCollection/createIndex on 'readinglist' only) ===")
    client = MongoClient(uri, serverSelectionTimeoutMS=8000)
    db = client[DB]
    marker = {"_id": "role-demo", "title": "role demo", "created_at": datetime.now(timezone.utc)}
    attempt("read books in readinglist", lambda: db.books.find_one())
    attempt("insert into readinglist.books", lambda: db.books.replace_one({"_id": "role-demo"}, marker, upsert=True))
    attempt("delete from readinglist.books", lambda: db.books.delete_one({"_id": "role-demo"}))
    attempt("read ANOTHER database (sample_mflix)", lambda: client["sample_mflix"]["movies"].find_one())
    attempt("drop a collection", lambda: db.drop_collection("role_demo_tmp"))
    attempt("drop the whole database", lambda: client.drop_database(DB))
    attempt("create a new database user", lambda: db.command("createUser", "hacker", pwd="x", roles=[]))


def check_readonly_user(uri):
    print("\n=== Read-only user (built-in 'read' role on 'readinglist') ===")
    db = MongoClient(uri, serverSelectionTimeoutMS=8000)[DB]
    attempt("read books", lambda: db.books.find_one())
    attempt("insert a book", lambda: db.books.insert_one({"title": "should fail"}))
    attempt("delete books", lambda: db.books.delete_many({}))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    check_app_user(sys.argv[1])
    if len(sys.argv) > 2:
        check_readonly_user(sys.argv[2])
