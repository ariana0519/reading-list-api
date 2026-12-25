"""
books.py - The main REST resource: a user's reading list (full CRUD).

    GET    /api/books            list my books (filter with ?status=reading)
    POST   /api/books            add a book; details fetched from Open Library
    GET    /api/books/<id>       get one of my books
    PUT    /api/books/<id>       update status / rating / notes
    DELETE /api/books/<id>       remove a book
    GET    /api/search?q=...     search Open Library directly (external API)

Every endpoint requires login, and every database query is filtered by
owner_id, so a user can never read or change another user's books. Asking
for someone else's book gives 404 (not 403) so we don't reveal it exists.
"""

import uuid
from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify, request

from .auth import login_required
from .db import get_db
from .errors import json_error
from .openlibrary import ExternalAPIError, search_books

bp = Blueprint("books", __name__, url_prefix="/api")

STATUSES = ("want_to_read", "reading", "finished")
# Fields a client is allowed to change with PUT.
EDITABLE = ("status", "rating", "notes")


def to_json(book: dict) -> dict:
    """Convert a MongoDB document into the JSON we send back."""
    out = {k: v for k, v in book.items() if k not in ("_id", "owner_id")}
    out["id"] = book["_id"]
    for key in ("created_at", "updated_at"):
        if isinstance(out.get(key), datetime):
            out[key] = out[key].isoformat()
    return out


def validate_fields(data: dict):
    """Check status/rating/notes. Returns (clean_dict, error_message)."""
    clean = {}
    if "status" in data:
        if data["status"] not in STATUSES:
            return None, f"status must be one of {', '.join(STATUSES)}"
        clean["status"] = data["status"]
    if "rating" in data:
        r = data["rating"]
        if r is not None and (not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 5):
            return None, "rating must be a whole number from 1 to 5, or null"
        clean["rating"] = r
    if "notes" in data:
        if not isinstance(data["notes"], str) or len(data["notes"]) > 2000:
            return None, "notes must be text of at most 2000 characters"
        clean["notes"] = data["notes"]
    return clean, None


def find_my_book(book_id: str):
    """Fetch a book only if it belongs to the logged-in user."""
    return get_db().books.find_one({"_id": book_id, "owner_id": g.user["_id"]})


# ----------------------------------------------------------------- search ---

@bp.get("/search")
@login_required
def search():
    """Proxy a search to Open Library. 200, 400 no query, 503 API down."""
    q = request.args.get("q", "").strip()
    if not q:
        return json_error(400, "Add a search term, e.g. /api/search?q=dune")
    try:
        results = search_books(
            current_app.config["OPENLIBRARY_URL"], q,
            limit=5, timeout=current_app.config["EXTERNAL_API_TIMEOUT"],
        )
    except ExternalAPIError as exc:
        return json_error(503, f"Book search is temporarily unavailable: {exc}")
    return jsonify(query=q, results=results), 200


# ------------------------------------------------------------------- CRUD ---

@bp.get("/books")
@login_required
def list_books():
    """READ all of my books, newest first. Optional ?status= filter."""
    query = {"owner_id": g.user["_id"]}
    status = request.args.get("status")
    if status:
        if status not in STATUSES:
            return json_error(400, f"status must be one of {', '.join(STATUSES)}")
        query["status"] = status
    books = get_db().books.find(query).sort("created_at", -1)
    return jsonify([to_json(b) for b in books]), 200


@bp.post("/books")
@login_required
def create_book():
    """
    CREATE a book from a title. We look the title up on Open Library and
    copy the best match's author, year, pages and cover into our database.
    If Open Library is down, the book is still saved with just the title and
    "details_found": false, so the user is never blocked by the external API.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error(400, "Send a JSON body, e.g. {\"title\": \"Dune\"}")
    title = str(data.get("title", "")).strip()
    if not title:
        return json_error(400, "title is required")

    fields, err = validate_fields(data)
    if err:
        return json_error(400, err)

    details, warning = {}, None
    try:
        matches = search_books(
            current_app.config["OPENLIBRARY_URL"], title,
            limit=1, timeout=current_app.config["EXTERNAL_API_TIMEOUT"],
        )
        if matches:
            details = matches[0]
        else:
            warning = "No match found on Open Library; saved with your title only"
    except ExternalAPIError as exc:
        warning = f"{exc}; saved with your title only"

    now = datetime.now(timezone.utc)
    book = {
        "_id": uuid.uuid4().hex,
        "owner_id": g.user["_id"],
        "title": details.get("title") or title,
        "author": details.get("author"),
        "year": details.get("year"),
        "pages": details.get("pages"),
        "cover_url": details.get("cover_url"),
        "openlibrary_id": details.get("openlibrary_id"),
        "readable": bool(details.get("readable")),   # free public-domain scan?
        "ia_ids": details.get("ia_ids") or [],       # Internet Archive copies
        "details_found": bool(details),
        "status": "want_to_read",
        "rating": None,
        "notes": "",
        "created_at": now,
        "updated_at": now,
    }
    book.update(fields)  # status/rating/notes supplied by the client, if any
    get_db().books.insert_one(book)

    body = to_json(book)
    if warning:
        body["warning"] = warning
    resp = jsonify(body)
    resp.headers["Location"] = f"/api/books/{book['_id']}"
    return resp, 201


@bp.get("/books/<book_id>")
@login_required
def get_book(book_id):
    """READ one book. 200 or 404."""
    book = find_my_book(book_id)
    if not book:
        return json_error(404, "Book not found")
    return jsonify(to_json(book)), 200


@bp.put("/books/<book_id>")
@login_required
def update_book(book_id):
    """UPDATE status, rating and/or notes. 200, 400 or 404."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error(400, "Send a JSON body with status, rating and/or notes")

    unknown = set(data) - set(EDITABLE)
    if unknown:
        return json_error(400, f"Can't change: {', '.join(sorted(unknown))}. Editable: {', '.join(EDITABLE)}")

    fields, err = validate_fields(data)
    if err:
        return json_error(400, err)
    if not fields:
        return json_error(400, "Nothing to update")

    fields["updated_at"] = datetime.now(timezone.utc)
    result = get_db().books.update_one(
        {"_id": book_id, "owner_id": g.user["_id"]}, {"$set": fields}
    )
    if result.matched_count == 0:
        return json_error(404, "Book not found")
    return jsonify(to_json(find_my_book(book_id))), 200


@bp.delete("/books/<book_id>")
@login_required
def delete_book(book_id):
    """DELETE a book. 200 with a confirmation, or 404."""
    result = get_db().books.delete_one({"_id": book_id, "owner_id": g.user["_id"]})
    if result.deleted_count == 0:
        return json_error(404, "Book not found")
    return jsonify(message="Book deleted", id=book_id), 200
