"""
users.py - Account management endpoints.

    GET    /api/users/me         my profile
    PUT    /api/users/me         change my name and/or password
    DELETE /api/users/me         delete my account, books and sessions
    GET    /api/users            ADMIN ONLY: list every account
    DELETE /api/users/<id>       ADMIN ONLY: remove an account

Ordinary users get 403 Forbidden on the admin endpoints.
"""

from flask import Blueprint, g, jsonify, request

from .auth import admin_required, check_password, hash_password, login_required, password_problem, public_user
from .db import get_db
from .errors import json_error

bp = Blueprint("users", __name__, url_prefix="/api/users")


def _delete_account(user_id: str):
    """Remove a user plus everything they own, so no orphaned data is left."""
    db = get_db()
    db.books.delete_many({"owner_id": user_id})
    db.sessions.delete_many({"user_id": user_id})
    return db.users.delete_one({"_id": user_id})


@bp.get("/me")
@login_required
def me():
    return jsonify(public_user(g.user)), 200


@bp.put("/me")
@login_required
def update_me():
    """Change name, or password (the current password must be supplied)."""
    data = request.get_json(silent=True) or {}
    changes = {}

    if "name" in data:
        changes["name"] = str(data["name"]).strip() or None

    if "new_password" in data:
        if not check_password(str(data.get("current_password", "")), g.user["password_hash"]):
            return json_error(401, "current_password is incorrect")
        problem = password_problem(str(data["new_password"]))
        if problem:
            return json_error(400, problem)
        changes["password_hash"] = hash_password(str(data["new_password"]))

    if not changes:
        return json_error(400, "Send name and/or new_password + current_password")

    db = get_db()
    db.users.update_one({"_id": g.user["_id"]}, {"$set": changes})
    if "password_hash" in changes:
        # Changing password logs out every OTHER session (e.g. a stolen token).
        db.sessions.delete_many({"user_id": g.user["_id"], "jti": {"$ne": g.jti}})
    return jsonify(public_user(db.users.find_one({"_id": g.user["_id"]}))), 200


@bp.delete("/me")
@login_required
def delete_me():
    _delete_account(g.user["_id"])
    return jsonify(message="Account deleted"), 200


@bp.get("")
@admin_required
def list_users():
    """Admin view: every account plus how many books each has."""
    db = get_db()
    users = []
    for u in db.users.find().sort("created_at", 1):
        info = public_user(u)
        info["book_count"] = db.books.count_documents({"owner_id": u["_id"]})
        users.append(info)
    return jsonify(users), 200


@bp.delete("/<user_id>")
@admin_required
def delete_user(user_id):
    if user_id == g.user["_id"]:
        return json_error(400, "Use DELETE /api/users/me to delete your own account")
    if _delete_account(user_id).deleted_count == 0:
        return json_error(404, "User not found")
    return jsonify(message="User deleted", id=user_id), 200
