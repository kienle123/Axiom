"""Disposable, versioned CPU analysis and FTS5 cache, separate from scientific edits."""

import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

from .locations import application_support

_LOCK = threading.RLock()
CACHE_VERSION = 1


def cache_path(root):
    if os.getenv("AXIOM_CACHE_DIR"):
        base = Path(os.environ["AXIOM_CACHE_DIR"]).expanduser()
    elif root.resolve() == (application_support() / "data").resolve():
        base = (
            Path.home() / "Library/Caches/Axiom"
            if sys.platform == "darwin"
            else Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "axiom"
        )
    else:
        base = root / "cache"
    return base / "analysis-cache.sqlite"


class AnalysisCache:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
        CREATE TABLE IF NOT EXISTS entries(key TEXT PRIMARY KEY, created REAL NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY,entry_key TEXT NOT NULL REFERENCES entries(key) ON DELETE CASCADE,chunk_id TEXT NOT NULL,unit_id TEXT NOT NULL,role TEXT NOT NULL,label TEXT,section TEXT,page INTEGER,text TEXT NOT NULL,anchors TEXT NOT NULL,UNIQUE(entry_key,chunk_id));
        CREATE INDEX IF NOT EXISTS chunk_entry ON chunks(entry_key);
        CREATE VIRTUAL TABLE IF NOT EXISTS chunk_search USING fts5(text,content='chunks',content_rowid='id');
        CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN INSERT INTO chunk_search(rowid,text) VALUES(new.id,new.text); END;
        CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN INSERT INTO chunk_search(chunk_search,rowid,text) VALUES('delete',old.id,old.text); END;
            """)
        except sqlite3.DatabaseError as exc:
            db.close()
            raise ValueError(
                f"Analysis cache could not be opened. With Axiom stopped, move the disposable cache file and its -wal/-shm companions aside, then retry: {self.path}. Your papers and scientific edits remain in the separate data directory."
            ) from exc
        self.path.chmod(0o600)
        return db

    def get_or_build(self, key, build):
        started = time.perf_counter()
        with _LOCK:
            db = self.connect()
            try:
                row = db.execute("SELECT payload FROM entries WHERE key=?", (key,)).fetchone()
                if row:
                    try:
                        data = json.loads(row[0])
                        hit = True
                    except (ValueError, TypeError):
                        db.execute("DELETE FROM entries WHERE key=?", (key,))
                        db.commit()
                        row = None
                if not row:
                    data = build()
                    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("INSERT OR IGNORE INTO entries VALUES(?,?,?)", (key, time.time(), payload))
                    for chunk in data["chunks"]:
                        db.execute(
                            "INSERT OR IGNORE INTO chunks(entry_key,chunk_id,unit_id,role,label,section,page,text,anchors) VALUES(?,?,?,?,?,?,?,?,?)",
                            (
                                key,
                                chunk["id"],
                                chunk["unit_id"],
                                chunk["role"],
                                chunk["label"],
                                chunk["section"],
                                chunk["page"],
                                chunk["text"],
                                json.dumps(chunk["anchors"], ensure_ascii=False),
                            ),
                        )
                    db.commit()
                    hit = False
                return data, {
                    "hit": hit,
                    "key": key,
                    "seconds": round(time.perf_counter() - started, 4),
                    "database_bytes": db.execute("PRAGMA page_count").fetchone()[0]
                    * db.execute("PRAGMA page_size").fetchone()[0],
                }
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

    def search(self, key, query, limit=12):
        tokens = re.findall(r"\w+", query, flags=re.UNICODE)[:30]
        if not tokens:
            return []
        match = " OR ".join('"' + t + '"' for t in tokens)
        db = self.connect()
        try:
            rows = db.execute(
                "SELECT c.*,bm25(chunk_search) AS rank FROM chunk_search JOIN chunks c ON c.id=chunk_search.rowid WHERE chunk_search MATCH ? AND c.entry_key=? AND c.role NOT IN ('bibliography','section') ORDER BY rank,c.id LIMIT ?",
                (match, key, limit),
            ).fetchall()
            return [{**dict(r), "anchors": json.loads(r["anchors"])} for r in rows]
        finally:
            db.close()
