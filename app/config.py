"""
config.py - Central configuration for the Reading List API.

All settings come from environment variables so that the same code runs
locally (values from a .env file) and on Kubernetes (values injected from a
Kubernetes Secret). Nothing secret is ever hard-coded in the source.
"""

import os


class Config:
    # Connection string for MongoDB Atlas, e.g.
    # mongodb+srv://USER:PASSWORD@cluster0.xxxxx.mongodb.net/
    MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")

    # Name of the database inside the cluster. The Atlas database user is
    # only granted permissions on THIS database (see README).
    MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "readinglist")

    # Secret used to sign JWT session tokens. Must be long and random in
    # production; generate one with:
    #   python -c "import secrets; print(secrets.token_hex(32))"
    JWT_SECRET = os.environ.get("JWT_SECRET", "dev-only-change-me")

    # How long a login session token stays valid, in minutes.
    JWT_EXPIRY_MINUTES = int(os.environ.get("JWT_EXPIRY_MINUTES", "60"))

    # Base URL of the external REST service (Open Library). Needs no API key.
    OPENLIBRARY_URL = os.environ.get("OPENLIBRARY_URL", "https://openlibrary.org")

    # Seconds to wait for the external API before giving up.
    EXTERNAL_API_TIMEOUT = float(os.environ.get("EXTERNAL_API_TIMEOUT", "5"))

    # When true, any request that reached the load balancer over plain HTTP
    # is redirected to HTTPS (second line of defence behind the Ingress).
    FORCE_HTTPS = os.environ.get("FORCE_HTTPS", "false").lower() == "true"

    # bcrypt work factor. 12 is the commonly recommended default.
    BCRYPT_ROUNDS = int(os.environ.get("BCRYPT_ROUNDS", "12"))
