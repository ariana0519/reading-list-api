"""
make_admin.py - promote an existing account to the "admin" role.

Usage (from the project folder, with MONGO_URI set in .env):
    python scripts/make_admin.py you@example.com
"""
import os
import sys

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

if len(sys.argv) != 2:
    sys.exit("Usage: python scripts/make_admin.py <email>")

db = MongoClient(os.environ["MONGO_URI"])[os.environ.get("MONGO_DB_NAME", "readinglist")]
result = db.users.update_one({"email": sys.argv[1].lower()}, {"$set": {"role": "admin"}})
print("Promoted to admin." if result.matched_count else "No account with that email - register it first.")
