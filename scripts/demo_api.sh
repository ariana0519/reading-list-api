#!/usr/bin/env bash
# demo_api.sh - walks through every endpoint, printing the
# HTTP status code and response body of each call.
#
# Usage:  bash scripts/demo_api.sh https://34.120.10.20
#         bash scripts/demo_api.sh http://localhost:5001      (local)
#
# -k accepts the self-signed certificate. Needs only curl and python3.
set -uo pipefail
BASE="${1:?Give the base URL, e.g. https://34.120.10.20}"
EMAIL="demo$RANDOM@example.com"
PASS="password123"

call() {  # call METHOD PATH [JSON] - prints status + pretty JSON
  local method=$1 path=$2 body=${3:-}
  echo; echo ">>> $method $path ${body}"
  local args=(-k -s -w '\n%{http_code}' -X "$method" "$BASE$path" -H "Content-Type: application/json")
  [[ -n "${TOKEN:-}" ]] && args+=(-H "Authorization: Bearer $TOKEN")
  [[ -n "$body" ]] && args+=(-d "$body")
  local out; out=$(curl "${args[@]}")
  echo "HTTP $(tail -n1 <<<"$out")"
  sed '$d' <<<"$out" | python3 -m json.tool 2>/dev/null || sed '$d' <<<"$out"
  LAST=$(sed '$d' <<<"$out")
}
json() { python3 -c "import sys,json; print(json.load(sys.stdin)$1)" <<<"$LAST"; }

echo "===== HTTPS: plain HTTP gets redirected ====="
HOST=${BASE#*://}; curl -s -o /dev/null -w "http://$HOST/ -> HTTP %{http_code} redirect to %{redirect_url}\n" "http://$HOST/"

echo; echo "===== Accounts + hashed passwords ====="
call POST /api/auth/register "{\"email\":\"$EMAIL\",\"password\":\"$PASS\",\"name\":\"Demo\"}"
call POST /api/auth/register "{\"email\":\"$EMAIL\",\"password\":\"$PASS\"}"          # 409 duplicate
call POST /api/auth/login    "{\"email\":\"$EMAIL\",\"password\":\"wrongpass\"}"     # 401
call POST /api/auth/login    "{\"email\":\"$EMAIL\",\"password\":\"$PASS\"}"
TOKEN=$(json "['token']")
echo "(token saved)"

echo; echo "===== External API (Open Library) ====="
call GET "/api/search?q=the+hobbit"

echo; echo "===== CRUD ====="
call POST /api/books '{"title":"dune"}'
ID=$(json "['id']")
call POST /api/books '{"title":"pride and prejudice","status":"reading"}'
call GET  /api/books
call GET  "/api/books/$ID"
call PUT  "/api/books/$ID" '{"status":"finished","rating":5,"notes":"Loved it"}'
call PUT  "/api/books/$ID" '{"rating":11}'                                          # 400
call DELETE "/api/books/$ID"
call GET  "/api/books/$ID"                                                          # 404

echo; echo "===== Access control ====="
call GET /api/users                                                                 # 403 not admin
call POST /api/auth/logout
call GET /api/books                                                                 # 401 logged out
