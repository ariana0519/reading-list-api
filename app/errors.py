"""
errors.py - Turn every error into a consistent JSON response.

Without this, Flask returns HTML error pages, which is wrong for a REST API.
Every error body has the same shape:  {"error": "<status name>", "message": "..."}
"""

import logging

from flask import jsonify
from pymongo.errors import PyMongoError
from werkzeug.exceptions import HTTPException

log = logging.getLogger(__name__)


def json_error(status: int, message: str):
    """Helper used by the route code to return an error response."""
    names = {
        400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
        404: "Not Found", 405: "Method Not Allowed", 409: "Conflict",
        415: "Unsupported Media Type", 429: "Too Many Requests", 500: "Internal Server Error",
        503: "Service Unavailable",
    }
    return jsonify(error=names.get(status, "Error"), message=message), status


def register_error_handlers(app):
    @app.errorhandler(HTTPException)
    def handle_http(exc):
        # Covers 404 for unknown routes, 405 for wrong methods, etc.
        return json_error(exc.code, exc.description)

    @app.errorhandler(PyMongoError)
    def handle_db(exc):
        # Atlas unreachable, timed out, or refused the operation. Tell the
        # client the service is temporarily unavailable instead of crashing.
        log.error("Database error: %s", exc)
        return json_error(503, "Database temporarily unavailable, please retry")

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        # Log the full stack trace for us, but never leak it to the client.
        log.exception("Unhandled error")
        return json_error(500, "Something went wrong on the server")
