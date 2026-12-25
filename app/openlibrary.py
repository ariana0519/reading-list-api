"""
openlibrary.py - Client for the external REST service.

The Reading List uses the Open Library Search API to fill in book details
(author, first published year, page count, cover image) from just a title.
It is free and needs no API key.

Docs: https://openlibrary.org/dev/docs/api/search

Reliability features:
  * a timeout on every call, so a slow API can't hang our workers;
  * automatic retries with back-off for 429/5xx responses;
  * every failure is caught and returned as an error message instead of
    crashing the request. Callers decide what to do (e.g. save the book
    anyway without the extra details).
"""

import re

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Open Library asks API users to send an identifying User-Agent.
HEADERS = {"User-Agent": "ReadingListAPI/1.0 (+https://github.com/ariana0519/reading-list-api)"}

# Only ask for the fields we use, which keeps responses small and fast.
# ebook_access/ia tell us whether a free, public-domain scan exists on the
# Internet Archive (a second external service) so the web page can open it.
FIELDS = "key,title,author_name,first_publish_year,number_of_pages_median,cover_i,ebook_access,ia"

# Internet Archive identifiers are simple slugs. Anything else is dropped so
# a bad value from the API can never be turned into a strange URL.
SAFE_IA_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
MAX_IA_IDS = 5  # a few copies, so the reader can offer "Try another copy"


class ExternalAPIError(Exception):
    """Raised when Open Library can't be reached or sends a bad response."""


def _session():
    """A requests Session that retries twice on rate limits/server errors."""
    retry = Retry(
        total=2,
        backoff_factor=0.5,  # waits 0.5s, then 1s
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers.update(HEADERS)
    return s


_http = _session()


def _to_book(doc: dict) -> dict:
    """Convert one Open Library search result into our book fields."""
    cover_id = doc.get("cover_i")
    authors = doc.get("author_name") or []
    # Only books Open Library marks as "public" (out of copyright) can be read
    # free; "borrowable" ones need an Open Library account, so we link instead.
    public = doc.get("ebook_access") == "public"
    ia_ids = [i for i in (doc.get("ia") or []) if isinstance(i, str) and SAFE_IA_ID.match(i)]
    ia_ids = ia_ids[:MAX_IA_IDS] if public else []
    return {
        "title": doc.get("title"),
        "author": ", ".join(authors[:3]) if authors else None,
        "year": doc.get("first_publish_year"),
        "pages": doc.get("number_of_pages_median"),
        "cover_url": f"https://covers.openlibrary.org/b/id/{cover_id}-M.jpg" if cover_id else None,
        "openlibrary_id": doc.get("key"),  # e.g. "/works/OL82563W"
        "readable": bool(ia_ids),
        "ia_ids": ia_ids,
    }


def search_books(base_url: str, query: str, limit: int = 5, timeout: float = 5.0) -> list[dict]:
    """
    Search Open Library by title/keywords and return up to `limit` books.
    Raises ExternalAPIError if the service is unavailable.
    """
    try:
        resp = _http.get(
            f"{base_url}/search.json",
            params={"q": query, "limit": limit, "fields": FIELDS},
            timeout=timeout,
        )
    except requests.Timeout:
        raise ExternalAPIError("Open Library timed out")
    except requests.RequestException as exc:
        # DNS failure, connection refused, retries exhausted, etc.
        raise ExternalAPIError(f"Could not reach Open Library ({exc.__class__.__name__})")

    if resp.status_code != 200:
        raise ExternalAPIError(f"Open Library returned HTTP {resp.status_code}")

    try:
        docs = resp.json().get("docs", [])
    except ValueError:
        raise ExternalAPIError("Open Library sent an invalid response")

    return [_to_book(d) for d in docs]
