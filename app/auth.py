"""
auth.py - User accounts, password hashing and session tokens.

How it works:
  1. Register: the password is hashed with bcrypt (a slow, salted hash made
     for passwords) and only the hash is stored. The plain password never
     touches the database or the logs.
  2. Login: bcrypt checks the password against the stored hash. If it
     matches, we issue a JWT session token signed with JWT_SECRET, and record
     the token's unique id ("jti") in the `sessions` collection.
  3. Every protected request sends "Authorization: Bearer <token>". The
     @login_required decorator checks the signature, the expiry AND that
     the session still exists in the database (so logout really works).
  4. Logout deletes the session record, so the token stops working at once.

Roles: every user is either "user" or "admin". @admin_required restricts
admin-only endpoints. Users can only ever see their own books.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache, wraps

import bcrypt
import jwt
from flask import Blueprint, current_app, g, jsonify, request
from pymongo.errors import DuplicateKeyError

from .db import LOGIN_WINDOW_SECONDS, get_db
from .errors import json_error

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt ignores everything after 72 bytes
MAX_FAILED_LOGINS = 5


# ---------------------------------------------------------------- hashing ---

def hash_password(password: str) -> str:
    """Return a bcrypt hash (salt is generated and embedded automatically)."""
    rounds = current_app.config["BCRYPT_ROUNDS"]
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds)).decode()


def check_password(password: str, hashed: str) -> bool:
    """Constant-time comparison of a password against a stored bcrypt hash."""
    return bcrypt.checkpw(password.encode(), hashed.encode())


@lru_cache
def _dummy_hash(rounds: int) -> str:
    """A hash that matches nobody, checked when the email isn't registered."""
    return bcrypt.hashpw(uuid.uuid4().hex.encode(), bcrypt.gensalt(rounds)).decode()


def password_problem(password: str) -> str | None:
    """Return why a new password isn't acceptable, or None if it is fine."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes"
    return None


# ----------------------------------------------------------------- tokens ---

def create_session(user: dict) -> str:
    """Issue a signed JWT and store its id so the session can be revoked."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=current_app.config["JWT_EXPIRY_MINUTES"])
    jti = uuid.uuid4().hex

    get_db().sessions.insert_one({
        "jti": jti,
        "user_id": user["_id"],
        "created_at": now,
        "expires_at": expires,  # TTL index deletes the record after this
    })

    payload = {"sub": user["_id"], "role": user["role"], "jti": jti, "iat": now, "exp": expires}
    return jwt.encode(payload, current_app.config["JWT_SECRET"], algorithm="HS256")


def _current_session():
    """Validate the Bearer token. Returns (user, jti) or a JSON error response."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None, json_error(401, "Missing 'Authorization: Bearer <token>' header")

    token = header.removeprefix("Bearer ").strip()
    try:
        # Checks the signature and the "exp" expiry claim.
        payload = jwt.decode(token, current_app.config["JWT_SECRET"], algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        return None, json_error(401, "Session expired, please log in again")
    except jwt.InvalidTokenError:
        return None, json_error(401, "Invalid token")

    db = get_db()
    # The session must still exist; it is deleted on logout.
    if not db.sessions.find_one({"jti": payload["jti"]}):
        return None, json_error(401, "Session has been logged out")

    user = db.users.find_one({"_id": payload["sub"]})
    if not user:
        return None, json_error(401, "Account no longer exists")
    return (user, payload["jti"]), None


def login_required(view):
    """Decorator: only logged-in users can call this endpoint."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        result, error = _current_session()
        if error:
            return error
        g.user, g.jti = result
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    """Decorator: only logged-in users with role 'admin' can call this."""
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if g.user.get("role") != "admin":
            return json_error(403, "Admin access required")
        return view(*args, **kwargs)
    return wrapper


def public_user(user: dict) -> dict:
    """The user fields that are safe to return. Never includes the hash."""
    return {
        "id": user["_id"],
        "email": user["email"],
        "name": user.get("name"),
        "role": user["role"],
        "created_at": user["created_at"].isoformat(),
    }


# ----------------------------------------------------------------- routes ---

@bp.post("/register")
def register():
    """Create an account. 201 on success, 400 bad input, 409 email taken."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    name = str(data.get("name", "")).strip() or None

    if not EMAIL_RE.match(email):
        return json_error(400, "A valid email is required")
    problem = password_problem(password)
    if problem:
        return json_error(400, problem)

    user = {
        "_id": uuid.uuid4().hex,
        "email": email,
        "name": name,
        "password_hash": hash_password(password),
        "role": "user",  # admins are promoted with scripts/make_admin.py
        "created_at": datetime.now(timezone.utc),
    }
    try:
        get_db().users.insert_one(user)
    except DuplicateKeyError:
        return json_error(409, "An account with that email already exists")

    return jsonify(public_user(user)), 201


@bp.post("/login")
def login():
    """Check credentials and return a session token. 200, 401 or 429."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    db = get_db()
    now = datetime.now(timezone.utc)

    # Slow down password guessing: too many recent failures locks the email
    # out for a while. Stored in MongoDB so the limit is shared by every pod.
    window_start = now - timedelta(seconds=LOGIN_WINDOW_SECONDS)
    failures = db.login_attempts.count_documents({"email": email, "at": {"$gt": window_start}})
    if failures >= MAX_FAILED_LOGINS:
        return json_error(429, "Too many failed logins, please try again later")

    user = db.users.find_one({"email": email})
    # Same message and same amount of bcrypt work whether the email or the
    # password is wrong, so neither the reply nor its timing gives it away.
    stored = user["password_hash"] if user else _dummy_hash(current_app.config["BCRYPT_ROUNDS"])
    if not check_password(password, stored) or not user:
        db.login_attempts.insert_one({"email": email, "at": now})
        return json_error(401, "Incorrect email or password")
    db.login_attempts.delete_many({"email": email})

    token = create_session(user)
    return jsonify(
        token=token,
        token_type="Bearer",
        expires_in_minutes=current_app.config["JWT_EXPIRY_MINUTES"],
        user=public_user(user),
    ), 200


@bp.post("/logout")
@login_required
def logout():
    """End the current session; the token stops working immediately."""
    get_db().sessions.delete_one({"jti": g.jti})
    return jsonify(message="Logged out"), 200
