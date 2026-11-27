"""Disposable, versioned CPU analysis and FTS5 cache, separate from scientific edits."""

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from .locations import application_support
from .offline_indices import search_normalize, search_tokens

_LOCK = threading.RLock()
CACHE_VERSION = 2

_STOP_WORDS = {
    "a",
    "an",
    "the",
    "of",
    "in",
    "on",
    "for",
    "to",
    "by",
    "from",
    "with",
    "and",
    "or",
    "is",
    "are",
    "be",
    "we",
    "our",
    "that",
    "this",
}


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
            cols = {row["name"] for row in db.execute("PRAGMA table_info(chunks)").fetchall()}
            if cols and "search_text" not in cols:
                # Disposable cache upgrade (v1 -> v2): drop old tables cleanly.
                db.executescript("""
                    DROP TRIGGER IF EXISTS chunks_ai;
                    DROP TRIGGER IF EXISTS chunks_ad;
                    DROP TABLE IF EXISTS chunk_search;
                    DROP TABLE IF EXISTS chunks;
                    DROP TABLE IF EXISTS entries;
                """)
            db.executescript("""
        CREATE TABLE IF NOT EXISTS entries(key TEXT PRIMARY KEY, created REAL NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS support_reports(entry_key TEXT NOT NULL REFERENCES entries(key) ON DELETE CASCADE, version TEXT NOT NULL, created REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(entry_key, version));
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY,entry_key TEXT NOT NULL REFERENCES entries(key) ON DELETE CASCADE,chunk_id TEXT NOT NULL,unit_id TEXT NOT NULL,role TEXT NOT NULL,label TEXT,section TEXT,page INTEGER,text TEXT NOT NULL,search_text TEXT NOT NULL DEFAULT '',anchors TEXT NOT NULL,UNIQUE(entry_key,chunk_id));
        CREATE INDEX IF NOT EXISTS chunk_entry ON chunks(entry_key);
        CREATE VIRTUAL TABLE IF NOT EXISTS chunk_search USING fts5(search_text,content='chunks',content_rowid='id');
        CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN INSERT INTO chunk_search(rowid,search_text) VALUES(new.id,new.search_text); END;
        CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN INSERT INTO chunk_search(chunk_search,rowid,search_text) VALUES('delete',old.id,old.search_text); END;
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
                            "INSERT OR IGNORE INTO chunks(entry_key,chunk_id,unit_id,role,label,section,page,text,search_text,anchors) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (
                                key,
                                chunk["id"],
                                chunk["unit_id"],
                                chunk["role"],
                                chunk["label"],
                                chunk["section"],
                                chunk["page"],
                                chunk["text"],
                                search_normalize(chunk["text"]),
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
        raw_tokens = search_tokens(query)[:30]
        content_tokens = [t for t in raw_tokens if t not in _STOP_WORDS and len(t) >= 2]
        tokens = content_tokens or raw_tokens
        if not tokens:
            return []
        unique = list(dict.fromkeys(tokens))[:30]
        match = " OR ".join('"' + t.replace('"', "") + '"' for t in unique)
        db = self.connect()
        try:
            rows = db.execute(
                "SELECT c.*,bm25(chunk_search) AS rank FROM chunk_search JOIN chunks c ON c.id=chunk_search.rowid WHERE chunk_search MATCH ? AND c.entry_key=? AND c.role NOT IN ('bibliography','section') ORDER BY rank,c.id LIMIT ?",
                (match, key, limit),
            ).fetchall()
            return [{**dict(r), "anchors": json.loads(r["anchors"])} for r in rows]
        finally:
            db.close()

    def get_or_build_support(self, entry_key, version, build):
        with _LOCK:
            db = self.connect()
            try:
                row = db.execute(
                    "SELECT payload FROM support_reports WHERE entry_key=? AND version=?",
                    (entry_key, version),
                ).fetchone()
                if row:
                    try:
                        return json.loads(row[0]), True
                    except (ValueError, TypeError):
                        db.execute(
                            "DELETE FROM support_reports WHERE entry_key=? AND version=?",
                            (entry_key, version),
                        )
                        db.commit()
                report = build()
                payload = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT OR REPLACE INTO support_reports(entry_key, version, created, payload) VALUES(?,?,?,?)",
                    (entry_key, version, time.time(), payload),
                )
                db.commit()
                return report, False
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()
