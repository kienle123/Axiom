"""Isolated browser test with a simulated Zotero API, never an installed runtime."""

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import uvicorn

from backend.run import workspace_lock

spec = importlib.util.spec_from_file_location(
    "zotero_test_fixture", Path(__file__).resolve().parents[2] / "tests/test_zotero.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
root = Path("/private/tmp/axiom-zotero-mock-ui")
root.mkdir(exist_ok=True)
with workspace_lock(root / "axiom"):
    client, store, state, pdf = module.setup.__wrapped__(root)
    state["items"][module.PARENT]["data"]["title"] = "SAMPLE · Hensen et al. (2015) — Bell experiment"
    state["items"][module.ATTACH]["data"]["title"] = "Original article PDF"
    state["items"]["PDF00002"] = module.item(
        "PDF00002",
        itemType="attachment",
        parentItem=module.PARENT,
        contentType="application/pdf",
        linkMode="imported_file",
        filename="alternate.pdf",
        title="Alternate attachment (test fixture)",
    )
    if not client.get("/api/projects").json():
        client.post("/api/projects", json={"name": "Zotero import test"})
    uvicorn.run(client.app, host="127.0.0.1", port=8002)
