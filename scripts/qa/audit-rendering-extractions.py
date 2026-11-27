"""Run fresh offline extractions only against the isolated rendering QA server."""

import json
from pathlib import Path

import httpx

output = Path("output/rendering-audit")
state = json.loads((output / "qa-workspace.json").read_text())
report = []
with httpx.Client(base_url=f"http://127.0.0.1:{state['port']}", trust_env=False, timeout=180) as client:
    health = client.get("/api/health").json()
    assert (
        Path(health["data_dir"]).resolve() == Path(state["workspace"]).resolve()
        and "axiom-rendering-qa-" in health["data_dir"]
    ), "Refusing to extract into a non-QA workspace"
    papers = client.get("/api/documents").json()
    for paper in papers:
        doc_id = paper["id"]
        previous = {n["id"] for n in client.get("/api/graph", params={"document_id": doc_id}).json()["nodes"]}
        response = client.post(f"/api/documents/{doc_id}/extract", json={"mode": "offline"})
        response.raise_for_status()
        nodes = [
            n
            for n in client.get("/api/graph", params={"document_id": doc_id}).json()["nodes"]
            if n["id"] not in previous
        ]
        assert len(nodes) == response.json()["count"] and all(
            n["candidate"] and n["version"] == 1 for n in nodes
        )
        sample = next((n for n in nodes if n["statement"].startswith("Theorem 1")), nodes[0])
        item = {
            "document_id": doc_id,
            "title": paper["title"],
            "fresh_nodes": len(nodes),
            "sample_id": sample["id"],
            "sample_prefix": sample["statement"][:180],
            "math_nodes": sum("$" in n["statement"] or "\\(" in n["statement"] for n in nodes),
            "all_new_nodes_pending_v1": True,
        }
        report.append(item)
        print(
            json.dumps({"title": paper["title"], "fresh_nodes": len(nodes), "sample_id": sample["id"]}),
            flush=True,
        )
(output / "fresh-extractions.json").write_text(json.dumps(report, indent=2) + "\n")
