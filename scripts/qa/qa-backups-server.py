"""Isolated backup UI checks using a synthetic PDF and a local Drive fixture.

Never selects a real Google account or writes the installed research workspace.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pymupdf
import uvicorn
from fastapi.testclient import TestClient

from backend import backups
from backend.main import create_app
from backend.run import workspace_lock

os.umask(0o077)
root = Path("/private/tmp/axiom-backups-browser-qa")
drive = root / "drive/My Drive/Axiom Backups"
drive.parent.mkdir(parents=True, exist_ok=True)
backups.drive_accounts = lambda: [
    {"id": "GoogleDrive-preview@example.org", "label": "Preview account (test workspace)", "path": str(drive)}
]
with workspace_lock(root / "data"):
    app = create_app(root / "data")
    client = TestClient(app)
    if not client.get("/api/documents").json():
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 50), "Backup preview: an engineering test paper")
            page.insert_text((40, 90), "Theorem 1. Every term in the sequence is bounded.")
            page.insert_text((40, 130), "Proof. Every term is at most one by construction. QED.")
            content = pdf.tobytes()
        response = client.post("/api/documents", files={"file": ("preview.pdf", content, "application/pdf")})
        response.raise_for_status()
        client.post(
            f"/api/documents/{response.json()['id']}/extract", json={"mode": "offline"}
        ).raise_for_status()
    uvicorn.run(app, host="127.0.0.1", port=8001)
