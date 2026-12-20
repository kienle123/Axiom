import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATABASE_VERSION = 4
LEGACY_TABLES = ("documents", "passages", "runs", "proposals", "nodes", "edges", "revisions")
PROJECT_TABLES = (
    "projects",
    "project_documents",
    "overview_nodes",
    "overview_edges",
    "citations",
    "citation_indexes",
)
GRAPH_TABLES = ("graph_customizations",)
V4_TABLES = ("node_visualizations", "paper_reading_state", "paper_notes")
ALL_TABLES = LEGACY_TABLES + PROJECT_TABLES + GRAPH_TABLES + V4_TABLES


def uid():
    return str(uuid.uuid4())


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False)


DDL = """
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, filename TEXT NOT NULL,
 title TEXT NOT NULL, authors TEXT NOT NULL, pages INTEGER NOT NULL,
 metadata TEXT NOT NULL, warnings TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS passages (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 page INTEGER NOT NULL, bbox TEXT NOT NULL, text TEXT NOT NULL,
 UNIQUE(document_id, page, id)
);
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 mode TEXT NOT NULL, status TEXT NOT NULL, config TEXT NOT NULL,
 input TEXT NOT NULL, output TEXT, error TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 run_id TEXT NOT NULL REFERENCES runs(id), kind TEXT NOT NULL CHECK(kind IN ('node','edge')),
 payload TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','accepted','rejected')),
 version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nodes (
 id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents(id),
 proposal_id TEXT UNIQUE REFERENCES proposals(id), payload TEXT NOT NULL,
 version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS edges (
 id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES nodes(id),
 target TEXT NOT NULL REFERENCES nodes(id), type TEXT NOT NULL, rationale TEXT NOT NULL,
 proposal_id TEXT UNIQUE REFERENCES proposals(id), created_at TEXT NOT NULL,
 CHECK(source != target), UNIQUE(source,target,type)
);
CREATE TABLE IF NOT EXISTS revisions (
 id TEXT PRIMARY KEY, entity_id TEXT NOT NULL, action TEXT NOT NULL,
 version INTEGER NOT NULL, before TEXT, after TEXT NOT NULL,
 note TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS passages_document ON passages(document_id);
CREATE INDEX IF NOT EXISTS proposals_document ON proposals(document_id);
CREATE INDEX IF NOT EXISTS revisions_entity ON revisions(entity_id);
"""

PROJECT_DDL = """
CREATE TABLE IF NOT EXISTS projects (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_documents (
 project_id TEXT NOT NULL REFERENCES projects(id), document_id TEXT NOT NULL REFERENCES documents(id),
 added_at TEXT NOT NULL, PRIMARY KEY(project_id,document_id)
);
CREATE TABLE IF NOT EXISTS overview_nodes (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 kind TEXT NOT NULL CHECK(kind IN ('paper','idea')), document_id TEXT REFERENCES documents(id),
 title TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', x REAL NOT NULL, y REAL NOT NULL,
 version INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS overview_paper_once ON overview_nodes(project_id,document_id) WHERE kind='paper';
CREATE TABLE IF NOT EXISTS overview_edges (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
 source TEXT NOT NULL REFERENCES overview_nodes(id), target TEXT NOT NULL REFERENCES overview_nodes(id),
 label TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1,
 archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 CHECK(source != target)
);
CREATE UNIQUE INDEX IF NOT EXISTS overview_edge_once ON overview_edges(source,target,label) WHERE archived=0;
CREATE TABLE IF NOT EXISTS citations (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), label TEXT NOT NULL,
 raw_text TEXT NOT NULL, anchors TEXT NOT NULL, doi TEXT, arxiv TEXT, url TEXT,
 linked_document_id TEXT REFERENCES documents(id), version INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS citations_document ON citations(document_id,label);
CREATE TABLE IF NOT EXISTS citation_indexes (
 document_id TEXT PRIMARY KEY REFERENCES documents(id), parser_version TEXT NOT NULL, indexed_at TEXT NOT NULL
);
"""

GRAPH_DDL = """
CREATE TABLE IF NOT EXISTS graph_customizations (
 entity_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('node','edge')),
 document_id TEXT REFERENCES documents(id), payload TEXT NOT NULL DEFAULT '{}',
 archived INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS graph_customizations_document ON graph_customizations(document_id,archived);
"""

V4_DDL = """
CREATE TABLE IF NOT EXISTS node_visualizations (
 id TEXT PRIMARY KEY,
 entity_id TEXT NOT NULL,
 document_id TEXT REFERENCES documents(id),
 modality TEXT NOT NULL CHECK(modality IN
  ('anatomy','derivation','quantitative_plot','stress_test','toy_template','toy_applet')),
 tier INTEGER NOT NULL CHECK(tier IN (0,1,2)),
 epistemic TEXT NOT NULL CHECK(epistemic IN
  ('exact_paper','derived_from_graph','illustrative_toy')),
 author_source TEXT NOT NULL CHECK(author_source IN ('tier0','mcp','in_app_llm','user')),
 model TEXT,
 title TEXT NOT NULL,
 spec_json TEXT NOT NULL,
 html_sha256 TEXT,
 html_bytes INTEGER,
 prompt_note TEXT NOT NULL DEFAULT '',
 source_node_version INTEGER NOT NULL,
 review_state TEXT NOT NULL DEFAULT 'unreviewed'
  CHECK(review_state IN ('unreviewed','verified','flagged')),
 pinned INTEGER NOT NULL DEFAULT 0,
 archived INTEGER NOT NULL DEFAULT 0,
 version INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_reading_state (
 document_id TEXT PRIMARY KEY REFERENCES documents(id),
 payload TEXT NOT NULL DEFAULT '{}',
 version INTEGER NOT NULL DEFAULT 1,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_notes (
 id TEXT PRIMARY KEY,
 document_id TEXT NOT NULL REFERENCES documents(id),
 entity_id TEXT,
 kind TEXT NOT NULL CHECK(kind IN ('paper_card','node_takeaway','selection_note')),
 payload TEXT NOT NULL DEFAULT '{}',
 archived INTEGER NOT NULL DEFAULT 0,
 version INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS paper_notes_paper_card_once
 ON paper_notes(document_id) WHERE kind='paper_card' AND entity_id IS NULL AND archived=0;
CREATE UNIQUE INDEX IF NOT EXISTS paper_notes_node_takeaway_once
 ON paper_notes(document_id,entity_id) WHERE kind='node_takeaway' AND entity_id IS NOT NULL AND archived=0;
"""

INDEX_DDL = """
CREATE INDEX IF NOT EXISTS nodes_document ON nodes(document_id);
CREATE INDEX IF NOT EXISTS edges_source ON edges(source);
CREATE INDEX IF NOT EXISTS edges_target ON edges(target);
CREATE INDEX IF NOT EXISTS runs_document_created ON runs(document_id, created_at);
CREATE INDEX IF NOT EXISTS proposals_document_kind_status ON proposals(document_id, kind, status);
CREATE INDEX IF NOT EXISTS project_documents_document ON project_documents(document_id);
CREATE INDEX IF NOT EXISTS node_viz_entity ON node_visualizations(entity_id, archived);
CREATE INDEX IF NOT EXISTS node_viz_document ON node_visualizations(document_id, archived);
CREATE INDEX IF NOT EXISTS paper_notes_document ON paper_notes(document_id, archived);
"""
REQUIRED_INDEXES = frozenset(
    {
        "nodes_document",
        "edges_source",
        "edges_target",
        "runs_document_created",
        "proposals_document_kind_status",
        "project_documents_document",
        "node_viz_entity",
        "node_viz_document",
        "paper_notes_document",
    }
)
ALL_TABLES_SET = frozenset(ALL_TABLES)


def validated_table(table: str, allowed: frozenset[str] = ALL_TABLES_SET) -> str:
    """Validate SQLite table names against an allowlist before SQL interpolation."""
    if table not in allowed:
        raise ValueError(f"Disallowed SQL table name: {table}")
    return table


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root.chmod(0o700)
        documents_dir = root / "documents"
        documents_dir.mkdir(exist_ok=True, mode=0o700)
        documents_dir.chmod(0o700)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in range(0, DATABASE_VERSION + 1):
                raise RuntimeError(
                    f"Workspace schema {version} is not supported by this Axiom version; no changes were made"
                )
            if 0 < version < DATABASE_VERSION:
                backups = root / "backups"
                backups.mkdir(exist_ok=True, mode=0o700)
                backup = sqlite3.connect(backups / f"before-schema-{DATABASE_VERSION}-{uid()}.sqlite")
                try:
                    db.backup(backup)
                finally:
                    backup.close()
                for path in backups.glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"):
                    path.chmod(0o600)
            if version < DATABASE_VERSION:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(
                    "BEGIN IMMEDIATE;\n"
                    + DDL
                    + PROJECT_DDL
                    + GRAPH_DDL
                    + V4_DDL
                    + INDEX_DDL
                    + f"\nPRAGMA user_version={DATABASE_VERSION};\nCOMMIT;"
                )
            else:
                existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
                if not REQUIRED_INDEXES <= existing:
                    db.executescript(INDEX_DDL)
        for name in ("knowledge.sqlite", "knowledge.sqlite-wal", "knowledge.sqlite-shm"):
            db_file = root / name
            if not db_file.is_symlink() and db_file.is_file():
                db_file.chmod(0o600)
        for pdf_file in documents_dir.glob("*.pdf"):
            if not pdf_file.is_symlink() and pdf_file.is_file():
                pdf_file.chmod(0o600)
        visualizations_dir = root / "visualizations"
        if visualizations_dir.is_symlink():
            raise RuntimeError("Refusing a symlinked visualizations directory")
        if visualizations_dir.is_dir():
            visualizations_dir.chmod(0o700)
            for item in visualizations_dir.rglob("*"):
                if item.is_symlink():
                    raise RuntimeError("Refusing symlinks inside the visualizations directory")
                if item.is_dir():
                    item.chmod(0o700)
                elif item.is_file() and item.suffix == ".html":
                    item.chmod(0o600)

    def recover_interrupted_runs(self):
        """Called only by the runner after taking the exclusive workspace lock."""
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE runs SET status='failed', error=? WHERE status='running'",
                (
                    "Extraction was interrupted when the application stopped. No automatic retry was made; review the run and start a new extraction if needed.",
                ),
            )
            return cursor.rowcount

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "knowledge.sqlite", timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def revision(db, entity, action, version, before, after, note=""):
    db.execute(
        "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
        (
            uid(),
            entity,
            action,
            version,
            dump(before) if before is not None else None,
            dump(after),
            note,
            now(),
        ),
    )
