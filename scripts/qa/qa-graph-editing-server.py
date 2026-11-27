"""Isolated graph editing UI with a synthetic paper; no installed library writes."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pymupdf
import uvicorn
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.run import workspace_lock

os.umask(0o077)
root = Path(tempfile.mkdtemp(prefix="axiom-graph-editing-qa-")) / "data"
with workspace_lock(root):
    app = create_app(root)
    client = TestClient(app)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), "Graph editing preview: bounded sequences")
        page.insert_text((40, 90), "Lemma 1. Every element of the sequence is bounded above by one.")
        page.insert_text((40, 140), "Theorem 2. The sequence remains bounded at every finite time.")
        page.insert_text((40, 190), "Proof. By Lemma 1, the upper bound follows at every finite time. QED.")
        data = pdf.tobytes()
    doc = client.post("/api/documents", files={"file": ("preview.pdf", data, "application/pdf")}).json()
    client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).raise_for_status()
    output = Path("output/graph-editing-audit")
    output.mkdir(parents=True, exist_ok=True)
    (output / "qa-workspace.json").write_text(
        json.dumps({"workspace": str(root.resolve()), "document_id": doc["id"], "port": 8001}, indent=2)
        + "\n"
    )
    uvicorn.run(app, host="127.0.0.1", port=8001)
