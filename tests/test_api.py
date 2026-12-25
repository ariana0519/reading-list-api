"""
test_api.py - Automated tests for the whole API.

Uses mongomock (an in-memory fake MongoDB) and a fake Open Library, so the
tests run offline in seconds:   pytest -q
"""

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

import app.auth as auth_module
import app.books as books_module
from app import create_app
from app.openlibrary import ExternalAPIError

FAKE_BOOK = {
    "title": "Dune", "author": "Frank Herbert", "year": 1965, "pages": 604,
    "cover_url": "https://covers.openlibrary.org/b/id/1-M.jpg", "openlibrary_id": "/works/OL1W",
}


@pytest.fixture
def client(monkeypatch):
    db = mongomock.MongoClient().db
    app = create_app({"TEST_DB": db, "BCRYPT_ROUNDS": 4, "JWT_SECRET": "test-secret-that-is-at-least-32-bytes", "SKIP_INDEXES": True})
    from app.db import init_indexes
    init_indexes(db)
    # Replace the real Open Library call with a fake one.
    monkeypatch.setattr(books_module, "search_books", lambda *a, **k: [FAKE_BOOK])
    c = app.test_client()
    c.db = db
    return c


def signup(client, email="a@test.com", password="password123"):
    client.post("/api/auth/register", json={"email": email, "password": password})
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {r.get_json()['token']}"}


def test_register_validation_and_duplicates(client):
    assert client.post("/api/auth/register", json={"email": "bad", "password": "password123"}).status_code == 400
    assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "short"}).status_code == 400
    r = client.post("/api/auth/register", json={"email": "a@b.com", "password": "password123"})
    assert r.status_code == 201 and "password_hash" not in r.get_json()
    assert client.post("/api/auth/register", json={"email": "A@b.com", "password": "password123"}).status_code == 409


def test_password_is_hashed_not_stored(client):
    client.post("/api/auth/register", json={"email": "a@b.com", "password": "password123"})
    stored = client.db.users.find_one({"email": "a@b.com"})["password_hash"]
    assert stored.startswith("$2b$") and "password123" not in stored


def test_login_and_logout(client):
    client.post("/api/auth/register", json={"email": "a@b.com", "password": "password123"})
    assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrongpass"}).status_code == 401
    h = signup(client, "a@b.com")
    assert client.get("/api/users/me", headers=h).status_code == 200
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    assert client.get("/api/users/me", headers=h).status_code == 401  # token revoked


def test_repeated_failed_logins_are_locked_out(client):
    client.post("/api/auth/register", json={"email": "a@b.com", "password": "password123"})
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrongpass"}).status_code == 401
    # Even the right password is refused until the window has passed.
    assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "password123"}).status_code == 429
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    client.db.login_attempts.update_many({}, {"$set": {"at": old}})
    assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "password123"}).status_code == 200


def test_successful_login_resets_the_failure_count(client):
    signup(client, "a@b.com")
    for _ in range(3):
        for _ in range(4):
            client.post("/api/auth/login", json={"email": "a@b.com", "password": "wrongpass"})
        assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "password123"}).status_code == 200


def test_unknown_email_still_does_a_password_check(client, monkeypatch):
    """Otherwise a faster reply would reveal which emails are registered."""
    checked = []
    monkeypatch.setattr(auth_module, "check_password", lambda pw, hashed: checked.append(hashed) or False)
    assert client.post("/api/auth/login", json={"email": "nobody@b.com", "password": "password123"}).status_code == 401
    assert len(checked) == 1 and checked[0].startswith("$2b$")


def test_passwords_bcrypt_would_cut_short_are_rejected(client):
    assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "x" * 73}).status_code == 400
    assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "x" * 72}).status_code == 201


def test_requires_login(client):
    assert client.get("/api/books").status_code == 401
    assert client.get("/api/books", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_full_crud(client):
    h = signup(client)
    r = client.post("/api/books", json={"title": "dune"}, headers=h)
    assert r.status_code == 201
    book = r.get_json()
    assert book["author"] == "Frank Herbert" and book["status"] == "want_to_read"
    assert r.headers["Location"] == f"/api/books/{book['id']}"

    assert len(client.get("/api/books", headers=h).get_json()) == 1
    assert client.get(f"/api/books/{book['id']}", headers=h).status_code == 200

    r = client.put(f"/api/books/{book['id']}", json={"status": "finished", "rating": 5}, headers=h)
    assert r.status_code == 200 and r.get_json()["rating"] == 5
    assert len(client.get("/api/books?status=finished", headers=h).get_json()) == 1

    assert client.delete(f"/api/books/{book['id']}", headers=h).status_code == 200
    assert client.get(f"/api/books/{book['id']}", headers=h).status_code == 404
    assert client.delete(f"/api/books/{book['id']}", headers=h).status_code == 404


def test_validation_errors(client):
    h = signup(client)
    assert client.post("/api/books", json={}, headers=h).status_code == 400
    assert client.post("/api/books", data="not json", headers=h).status_code == 400
    bid = client.post("/api/books", json={"title": "x"}, headers=h).get_json()["id"]
    assert client.put(f"/api/books/{bid}", json={"rating": 9}, headers=h).status_code == 400
    assert client.put(f"/api/books/{bid}", json={"status": "nope"}, headers=h).status_code == 400
    assert client.put(f"/api/books/{bid}", json={"title": "hack"}, headers=h).status_code == 400
    assert client.put("/api/books/missing", json={"rating": 3}, headers=h).status_code == 404


def test_users_cannot_see_each_others_books(client):
    alice, bob = signup(client, "alice@t.com"), signup(client, "bob@t.com")
    bid = client.post("/api/books", json={"title": "dune"}, headers=alice).get_json()["id"]
    assert client.get(f"/api/books/{bid}", headers=bob).status_code == 404
    assert client.put(f"/api/books/{bid}", json={"rating": 1}, headers=bob).status_code == 404
    assert client.delete(f"/api/books/{bid}", headers=bob).status_code == 404
    assert client.get("/api/books", headers=bob).get_json() == []


def test_admin_only_endpoints(client):
    h = signup(client, "user@t.com")
    assert client.get("/api/users", headers=h).status_code == 403
    client.db.users.update_one({"email": "user@t.com"}, {"$set": {"role": "admin"}})
    assert client.get("/api/users", headers=h).status_code == 200


def test_external_api_down_still_saves(client, monkeypatch):
    def boom(*a, **k):
        raise ExternalAPIError("Open Library timed out")
    monkeypatch.setattr(books_module, "search_books", boom)
    h = signup(client)
    r = client.post("/api/books", json={"title": "Some Book"}, headers=h)
    assert r.status_code == 201
    body = r.get_json()
    assert body["details_found"] is False and "timed out" in body["warning"]
    assert client.get("/api/search?q=dune", headers=h).status_code == 503


def test_https_redirect(client):
    client.application.config["FORCE_HTTPS"] = True
    r = client.get("/api/books", headers={"X-Forwarded-Proto": "http"})
    assert r.status_code == 301 and r.headers["Location"].startswith("https://")
    assert client.get("/health", headers={"X-Forwarded-Proto": "http"}).status_code == 200


def test_unknown_route_is_json_404(client):
    r = client.get("/nope")
    assert r.status_code == 404 and r.get_json()["error"] == "Not Found"


def test_web_page_and_api_info(client):
    r = client.get("/")
    assert r.status_code == 200 and b"Reading List" in r.data
    assert "script-src" not in r.headers["Content-Security-Policy"]  # default-src 'self' covers scripts
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert client.get("/static/app.js").status_code == 200
    r = client.get("/api")
    assert r.status_code == 200 and r.get_json()["name"] == "Reading List API"


def test_public_domain_books_are_readable():
    """Only Open Library 'public' books get Internet Archive copies, and bad IDs are dropped."""
    from app.openlibrary import _to_book
    free = _to_book({"title": "Pride and Prejudice", "ebook_access": "public",
                     "ia": ["prideprejudice00aust", "bad id/../x", "pride_1813"]})
    assert free["readable"] is True and free["ia_ids"] == ["prideprejudice00aust", "pride_1813"]
    modern = _to_book({"title": "Dune", "ebook_access": "borrowable", "ia": ["dune00herb"]})
    assert modern["readable"] is False and modern["ia_ids"] == []


def test_readable_book_is_saved_and_page_allows_reader(client, monkeypatch):
    monkeypatch.setattr(books_module, "search_books", lambda *a, **k: [
        dict(FAKE_BOOK, title="Pride and Prejudice", readable=True, ia_ids=["prideprejudice00aust"])])
    h = signup(client)
    body = client.post("/api/books", json={"title": "pride"}, headers=h).get_json()
    assert body["readable"] is True and body["ia_ids"] == ["prideprejudice00aust"]
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "frame-src https://archive.org" in csp
