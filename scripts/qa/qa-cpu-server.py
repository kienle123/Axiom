"""Isolated browser QA: real PDFs, pending proposals, no active research changes."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import uvicorn
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.run import workspace_lock

os.umask(0o077)
root = Path("/private/tmp/axiom-cpu-browser-qa")
with workspace_lock(root):
    app = create_app(root)
    client = TestClient(app)
    if not client.get("/api/documents").json():
        for file in sorted(Path("data/documents").glob("*.pdf")):
            doc = client.post(
                "/api/documents", files={"file": (file.name, file.read_bytes(), "application/pdf")}
            ).json()
            run = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"})
            assert run.status_code == 200, run.text
    uvicorn.run(app, host="127.0.0.1", port=8001)
