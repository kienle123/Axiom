"""FastAPI application factory assembling Axiom's security layer and domain routers."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api.documents import register_documents
from .api.extraction import register_extraction
from .api.graph import register_graph
from .api.reading import register_reading
from .api.security import register_security
from .core.locations import data_directory
from .core.store import Store
from .retrieval.semantic_model import register_semantic_setup
from .retrieval.service import register_analysis
from .sources.citations import register_citations
from .sources.math_html import register_source_math
from .sources.zotero import register_zotero
from .workspace.backups import register_backups
from .workspace.graph_editing import register_graph_editing
from .workspace.projects import register_projects

ROOT = Path(__file__).resolve().parents[1]


def create_app(
    data_dir: Path | None = None, *, allow_test_host: bool | None = None, require_auth: bool | None = None
):
    test_host_allowed = ("PYTEST_CURRENT_TEST" in os.environ) if allow_test_host is None else allow_test_host
    auth_required = ("PYTEST_CURRENT_TEST" not in os.environ) if require_auth is None else require_auth
    docs_enabled = os.getenv("AXIOM_ENABLE_DOCS", "").strip().lower() in {"1", "true", "yes"}
    app = FastAPI(
        title="Axiom local research workspace",
        version="0.1.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    store = Store(data_directory(data_dir))
    app.state.store = store

    register_security(app, store, test_host_allowed=test_host_allowed, auth_required=auth_required)
    ingest = register_documents(app, store, ROOT)
    register_extraction(app, store)
    register_graph(app, store)
    register_reading(app, store)
    add_to_project = register_projects(app, store)
    register_zotero(app, store, ingest, add_to_project)
    register_citations(app, store)
    register_analysis(app, store)
    register_semantic_setup(app, store)
    register_source_math(app, store)
    register_backups(app, store)
    register_graph_editing(app, store)

    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


# Uvicorn uses backend.main:create_app --factory. Importing this module does not
# create databases or touch a user's real workspace (important for tests/tools).
