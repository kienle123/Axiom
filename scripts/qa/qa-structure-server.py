"""Isolated source-structure browser checks; no active user data or model calls."""

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pymupdf
import uvicorn
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.run import workspace_lock

spec = importlib.util.spec_from_file_location(
    "structure_tests", Path(__file__).resolve().parents[2] / "tests/test_scientific_structure.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
root = Path("/private/tmp/axiom-structure-browser-qa")
with workspace_lock(root):
    app = create_app(root)
    client = TestClient(app)
    if not client.get("/api/documents").json():
        for title, texts in [
            ("UI test: proof dependencies", module.JOINT),
            ("UI test: derivation dependencies", [module.DERIVATION]),
            ("UI test: experimental claims", [module.EXPERIMENT]),
        ]:
            with pymupdf.open(stream=module.pdf_bytes(texts), filetype="pdf") as pdf:
                pdf.set_metadata({"title": title})
                content = pdf.tobytes()
            doc = client.post(
                "/api/documents", files={"file": (title + ".pdf", content, "application/pdf")}
            ).json()
            result = client.post(f"/api/documents/{doc['id']}/extract", json={})
            assert result.status_code == 200, result.text
    uvicorn.run(app, host="127.0.0.1", port=8001)
