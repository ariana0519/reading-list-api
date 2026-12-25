"""
wsgi.py - Entry point.

Production (Docker/Kubernetes):  gunicorn wsgi:app
Local development:               python wsgi.py   -> http://localhost:5001
"""
from dotenv import load_dotenv

load_dotenv()  # read .env when running locally; does nothing if there isn't one

from app import create_app  # noqa: E402  (must come after load_dotenv)

app = create_app()

if __name__ == "__main__":
    # Local only, debugger off: Flask's debugger lets anyone who can reach it run code.
    app.run(host="127.0.0.1", port=5001)
