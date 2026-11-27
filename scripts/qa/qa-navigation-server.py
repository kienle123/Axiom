"""Isolated UI navigation fixture; never opens the installed research database."""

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
root = Path(tempfile.mkdtemp(prefix="axiom-navigation-qa-")) / "data"
with workspace_lock(root):
    app = create_app(root)
    client = TestClient(app)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, text in [
            (45, "Navigation preview: bounded sequences"),
            (100, "Assumption 1. The sequence consists of nonnegative real numbers."),
            (160, "Definition 1. The partial sum is the sum of the first n elements."),
            (220, "Lemma 1. Each element is at most one."),
            (280, "Theorem 2. The partial sum is at most n."),
            (340, "Proof. By Lemma 1 and Definition 1, sum the n upper bounds. QED."),
            (400, "Corollary 1. The partial sums grow no faster than linearly."),
            (470, "An unlinked paragraph for reader navigation checks."),
        ]:
            page.insert_text((40, y), text, fontsize=11)
        page = pdf.new_page()
        page.insert_text((40, 60), "Second page for persistent reader navigation.")
        data = pdf.tobytes()
    response = client.post(
        "/api/documents", files={"file": ("navigation-preview.pdf", data, "application/pdf")}
    )
    response.raise_for_status()
    doc = response.json()
    response = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"})
    response.raise_for_status()
    passages = client.get(f"/api/documents/{doc['id']}/passages").json()
    shared = next(p for p in passages if "Theorem 2." in p["text"])
    r = client.post(
        "/api/nodes",
        json={
            "document_id": doc["id"],
            "knowledge": {
                "type": "claim",
                "statement": "A second interpretation of the theorem passage.",
                "anchors": [{"passage_id": shared["id"], "quote": shared["text"]}],
            },
            "presentation": {
                "name": "Alternative reading",
                "summary": "A manually added interpretation sharing the same passage.",
            },
        },
    )
    r.raise_for_status()
    output = Path("output/navigation-audit")
    output.mkdir(parents=True, exist_ok=True)
    (output / "qa-workspace.json").write_text(
        json.dumps(
            {
                "workspace": str(root.resolve()),
                "document_id": doc["id"],
                "shared_passage": shared["id"],
                "port": 8001,
            },
            indent=2,
        )
        + "\n"
    )
    uvicorn.run(app, host="127.0.0.1", port=8001)
