"""
db.py - MongoDB Atlas connection handling.

A single MongoClient is created per worker process and reused for every
request. MongoClient keeps an internal connection pool, so creating one per
request would be slow and wasteful. The connection string comes from the
environment (Kubernetes Secret), never from the code.
"""

from flask import current_app, g
from pymongo import MongoClient, ASCENDING, DESCENDING

# Module-level client, shared by all requests in this process.
_client = None

# How long a failed login counts towards the lockout (see auth.py).
LOGIN_WINDOW_SECONDS = 15 * 60


def get_client():
    """Return the shared MongoClient, creating it on first use."""
    global _client
    if _client is None:
        _client = MongoClient(
            current_app.config["MONGO_URI"],
            serverSelectionTimeoutMS=5000,  # fail fast if Atlas is unreachable
            connectTimeoutMS=5000,
            retryWrites=True,               # retry a write once on network blips
            appname="reading-list-api",
        )
    return _client


def get_db():
    """Return the application database, cached on Flask's request context."""
    if "db" not in g:
        # Tests can inject a fake database via app.config["TEST_DB"].
        test_db = current_app.config.get("TEST_DB")
        g.db = test_db if test_db is not None else get_client()[current_app.config["MONGO_DB_NAME"]]
    return g.db


def init_indexes(db):
    """
    Create the indexes the app relies on. Safe to run repeatedly.

    - users.email is unique, so two accounts cannot share an email.
    - sessions.expires_at is a TTL index: MongoDB deletes expired sessions
      automatically, so the sessions collection never grows forever.
    - books are queried by owner and sorted newest-first.
    """
    db.users.create_index([("email", ASCENDING)], unique=True)
    db.sessions.create_index([("jti", ASCENDING)], unique=True)
    db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
    # Failed logins are only kept for the lockout window, then MongoDB deletes them.
    db.login_attempts.create_index([("email", ASCENDING), ("at", DESCENDING)])
    db.login_attempts.create_index([("at", ASCENDING)], expireAfterSeconds=LOGIN_WINDOW_SECONDS)
    db.books.create_index([("owner_id", ASCENDING), ("created_at", DESCENDING)])
