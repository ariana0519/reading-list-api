"""
Reading List API - application factory.

create_app() builds the Flask app: loads config, registers the route
blueprints and JSON error handlers, enforces HTTPS when running behind the
load balancer, and adds security headers to every response.
"""

import logging
import os
import socket

from flask import Flask, jsonify, redirect, request, send_from_directory

from .config import Config
from .db import get_db, init_indexes
from .errors import register_error_handlers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    if app.config["JWT_SECRET"] == "dev-only-change-me" and os.environ.get("KUBERNETES_SERVICE_HOST"):
        # Refuse to run in the cluster with the placeholder secret.
        raise RuntimeError("JWT_SECRET must be set in the Kubernetes Secret")

    from . import auth, books, users
    app.register_blueprint(auth.bp)
    app.register_blueprint(books.bp)
    app.register_blueprint(users.bp)
    register_error_handlers(app)

    # ------------------------------------------------------- HTTPS ---
    @app.before_request
    def enforce_https():
        """
        The Google load balancer terminates TLS and tells us the original
        scheme in the X-Forwarded-Proto header. If a request arrived over
        plain HTTP, permanently redirect it to the HTTPS URL. (The Ingress
        also redirects; this is a second layer.) Health checks are exempt
        because the load balancer sends them over HTTP internally.
        """
        if not app.config["FORCE_HTTPS"] or request.path == "/health":
            return None
        if request.headers.get("X-Forwarded-Proto", "https") == "http":
            return redirect(request.url.replace("http://", "https://", 1), code=301)
        return None

    @app.after_request
    def security_headers(resp):
        # HSTS: browsers will only use HTTPS for this site for a year.
        if app.config["FORCE_HTTPS"]:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # Shows which pod answered: makes load balancing visible.
        resp.headers["X-Served-By"] = socket.gethostname()
        return resp

    # ------------------------------------------------------- web page ---
    @app.get("/")
    def web_app():
        """
        The browser front end: a single page (app/static/index.html) that
        talks to the same REST API below with fetch(). Its JavaScript and
        CSS live in separate files so a strict Content-Security-Policy can
        forbid inline scripts (protection against injected code).
        """
        resp = send_from_directory(app.static_folder, "index.html")
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' https://covers.openlibrary.org https://archive.org https://*.archive.org data:; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; "
            # The reader panel embeds Internet Archive's book viewer.
            "frame-src https://archive.org https://*.archive.org; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
        )
        return resp

    # -------------------------------------------------------- utility ---
    @app.get("/api")
    def index():
        """Simple description of the API (JSON)."""
        return jsonify(
            name="Reading List API",
            served_by=socket.gethostname(),
            endpoints={
                "auth": ["POST /api/auth/register", "POST /api/auth/login", "POST /api/auth/logout"],
                "books": ["GET /api/books", "POST /api/books", "GET /api/books/<id>",
                          "PUT /api/books/<id>", "DELETE /api/books/<id>"],
                "search": ["GET /api/search?q=<title>"],
                "users": ["GET /api/users/me", "PUT /api/users/me", "DELETE /api/users/me",
                          "GET /api/users (admin)", "DELETE /api/users/<id> (admin)"],
            },
        ), 200

    @app.get("/health")
    def health():
        """Liveness/readiness probe for Kubernetes and the load balancer."""
        return jsonify(status="ok"), 200

    @app.get("/health/db")
    def health_db():
        """Checks the Atlas connection; 503 if the database is unreachable."""
        get_db().command("ping")
        return jsonify(status="ok", database="connected"), 200

    # Create indexes once at startup (skipped in tests that inject a fake DB).
    if not app.config.get("SKIP_INDEXES"):
        with app.app_context():
            try:
                init_indexes(get_db())
            except Exception as exc:  # don't crash-loop if Atlas is briefly down
                app.logger.warning("Could not create indexes yet: %s", exc)

    return app
