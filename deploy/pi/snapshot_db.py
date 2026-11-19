"""Writes a consistent snapshot of the live database to the path given (safe while the app is running).
Used by make-package.ps1: python snapshot_db.py <destination.db>"""
import sqlite3
import sys

from cse_advisor.config import DATA_DIR

src = DATA_DIR / "cse_advisor.db"
source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
dest = sqlite3.connect(sys.argv[1])
source.backup(dest)
dest.close()
source.close()
print(f"snapshot of {src}")
