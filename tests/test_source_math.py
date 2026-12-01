import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.sources.math_html import import_source, load_source, pending_plan
from backend.sources.math_parser import Tree, descendants, mathml, parse_source

ID = "1234.56789v1"
HTML = r"""<html><head><script>throw new Error('never execute')</script></head><body>arXiv:1234.56789v1
<div class="ltx_theorem ltx_theorem_lemma" id="lemma1"><h6 class="ltx_title_theorem">Lemma 1.</h6><p>For a positive parameter n, the sequence satisfies <math display="inline" alttext="n/2"><semantics><mfrac><mi>n</mi><mn>2</mn></mfrac><annotation encoding="application/x-tex">n/2</annotation></semantics></math> and remains bounded.</p></div>
<div class="ltx_theorem" id="theorem2"><h6 class="ltx_title_theorem">Theorem 2.</h6><p>The bounded positive sequence obeys the stated limit <math display="inline" alttext="sqrt(n)"><msqrt><mi>n</mi></msqrt></math>.</p></div>
<div class="ltx_proof" id="proof2"><h6 class="ltx_title_proof">Proof.</h6><p>By Lemma 1, the positive sequence satisfies the stated bound and the desired conclusion follows. ∎</p></div>
</body></html>"""


def pdf_bytes():
    doc = pymupdf.open()
    page = doc.new_page()
    for y, text in [
        (45, "A source mathematics engineering fixture"),
        (80, "arXiv:" + ID),
        (130, "Lemma 1. For a positive parameter n, the sequence satisfies n/2 and remains bounded."),
        (170, "Theorem 2. The bounded positive sequence obeys the stated limit sqrt(n)."),
        (
            210,
            "Proof. By Lemma 1, the positive sequence satisfies the stated bound and the desired conclusion follows. QED.",
        ),
    ]:
        page.insert_textbox(pymupdf.Rect(40, y, 560, y + 35), text, fontsize=10)
    return doc.tobytes()


@pytest.fixture
def fixture(tmp_path):
    app = create_app(tmp_path / "workspace")
    client = TestClient(app)
    doc = client.post("/api/documents", files={"file": ("test.pdf", pdf_bytes(), "application/pdf")}).json()
    return app, client, doc


def test_source_converter_preserves_math_structures_and_ignores_scripts():
    data = parse_source(HTML, ID)
    assert len(data["units"]) == 3
    assert r"\frac{n}{2}" in data["units"][0]["statement"]
    assert r"\sqrt{n}" in data["units"][1]["statement"]
    assert data["units"][2]["key"] == "proof:theorem:2"
    assert "never execute" not in "".join(u["statement"] for u in data["units"])


def test_source_converter_keeps_unsupported_multiscripts_explicit():
    bad = HTML.replace("<msqrt><mi>n</mi></msqrt>", "<mmultiscripts><mi>n</mi></mmultiscripts>")
    data = parse_source(bad, ID)
    assert any(i["key"] == "theorem:2" for i in data["issues"])


def test_wrong_version_cannot_be_imported_or_silently_use_latest(fixture):
    app, client, doc = fixture
    with pytest.raises(ValueError, match="exact PDF arXiv version"):
        import_source(app.state.store, doc["id"], HTML.replace(ID, "1234.56789v2").encode())
    assert load_source(app.state.store, doc["id"]) is None


def test_download_requires_explicit_opt_in_and_fixed_pdf_identity(fixture, monkeypatch):
    app, client, doc = fixture
    calls = []
    monkeypatch.setattr(
        "backend.sources.math_html.download_source", lambda identity: calls.append(identity) or HTML.encode()
    )
    url = f"/api/documents/{doc['id']}/source-math"
    assert client.post(url, json={}).status_code == 422 and calls == []
    assert client.post(url, json={"allow_download": True}).status_code == 200 and calls == [ID]
    assert client.get(url).json()["source"]["unit_count"] == 3


def test_import_changes_no_scientific_records_and_is_durable(fixture):
    app, client, doc = fixture
    before = client.get("/api/export").json()["tables"]
    import_source(app.state.store, doc["id"], HTML.encode())
    assert client.get("/api/export").json()["tables"] == before
    from backend.core.store import Store

    assert load_source(Store(app.state.store.root), doc["id"])["arxiv_id"] == ID


def test_future_offline_extraction_uses_source_without_network(fixture, monkeypatch):
    app, client, doc = fixture
    import_source(app.state.store, doc["id"], HTML.encode())
    monkeypatch.setattr(
        "backend.sources.math_html.download_source", lambda *a: pytest.fail("No download during extraction")
    )
    run = client.post(f"/api/documents/{doc['id']}/extract", json={})
    assert run.status_code == 200, run.text
    graph = client.get("/api/graph", params={"document_id": doc["id"]}).json()
    lemma = next(n for n in graph["nodes"] if n["type"] == "lemma")
    assert r"\frac{n}{2}" in lemma["statement"] and r"\frac" not in lemma["original_statement"]
    assert lemma["candidate"] and set(lemma["evaluations"].values()) == {"unknown"}
    audit = client.get(f"/api/documents/{doc['id']}/runs").json()[0]
    assert audit["config"]["source_math"]["arxiv_id"] == ID and audit["config"]["source_math"]["applied"]


def test_existing_pending_formatting_is_previewed_atomic_and_preserves_provenance(fixture):
    app, client, doc = fixture
    client.post(f"/api/documents/{doc['id']}/extract", json={})
    source = import_source(app.state.store, doc["id"], HTML.encode())
    url = f"/api/documents/{doc['id']}/source-math"
    preview = client.get(url).json()
    assert preview["plan"]
    before = client.get("/api/export").json()["tables"]
    ids = [p["id"] for p in preview["plan"]]
    result = client.post(url + "/apply", json={"source_sha256": source["sha256"], "node_ids": ids})
    assert result.status_code == 200, result.text
    after = client.get("/api/export").json()["tables"]
    for table in before:
        if table not in ("proposals", "revisions"):
            assert before[table] == after[table]
    for node_id in ids:
        history = client.get("/api/history/" + node_id).json()
        a, b = history[-1]["before"], history[-1]["after"]
        assert (
            a["anchors"] == b["anchors"]
            and a["original_statement"] == b["original_statement"]
            and a["evaluations"] == b["evaluations"]
        )
    assert all(n["candidate"] for n in client.get("/api/graph").json()["nodes"] if n["id"] in ids)
    assert not client.get(url).json()["plan"]
    assert (
        client.post(url + "/apply", json={"source_sha256": source["sha256"], "node_ids": ids}).status_code
        == 409
    )


def test_edited_and_accepted_claims_are_never_overwritten(fixture):
    app, client, doc = fixture
    client.post(f"/api/documents/{doc['id']}/extract", json={})
    source = import_source(app.state.store, doc["id"], HTML.encode())
    nodes = [n for n in client.get("/api/graph").json()["nodes"] if n["candidate"]]
    edited = next(n for n in nodes if n["type"] == "lemma")
    accepted = next(n for n in nodes if n["type"] == "theorem")
    from backend.core.models import Knowledge

    k = {key: edited[key] for key in Knowledge.model_fields}
    k["statement"] = "My own corrected interpretation."
    assert (
        client.patch(
            "/api/nodes/" + edited["id"], json={"expected_version": edited["version"], "knowledge": k}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/proposals/" + accepted["id"] + "/review",
            json={"action": "accept", "expected_version": accepted["version"]},
        ).status_code
        == 200
    )
    plan, _ = pending_plan(app.state.store, doc["id"], source)
    assert not {edited["id"], accepted["id"]} & {p["id"] for p in plan}


def test_damaged_source_is_not_used_to_change_extraction(fixture):
    app, client, doc = fixture
    source = import_source(app.state.store, doc["id"], HTML.encode())
    folder = app.state.store.root / "math-sources" / doc["id"]
    (folder / (source["sha256"] + ".html")).write_text("changed")
    with pytest.raises(ValueError, match="damaged"):
        load_source(app.state.store, doc["id"])
    result = client.post(f"/api/documents/{doc['id']}/extract", json={})
    assert result.status_code == 422
    assert not any(n["candidate"] for n in client.get("/api/graph").json()["nodes"])


def test_zero_thickness_fraction_does_not_gain_a_fraction_bar():
    p = Tree()
    p.feed('<math><mfrac linethickness="0.0pt"><mi>n</mi><mi>k</mi></mfrac></math>')
    latex = mathml(next(descendants(p.root)))
    assert r"\genfrac{}{}{0pt}{}" in latex


def test_source_evidence_is_preserved_by_workspace_migration(fixture, tmp_path):
    app, client, doc = fixture
    source = import_source(app.state.store, doc["id"], HTML.encode())
    from backend.core.store import Store
    from backend.workspace.migration import migrate_workspace

    target = tmp_path / "migrated"
    migrate_workspace(app.state.store.root, target)
    recovered = load_source(Store(target), doc["id"])
    assert recovered["sha256"] == source["sha256"]
    assert (target / "math-sources" / doc["id"] / (source["sha256"] + ".html")).read_bytes() == HTML.encode()


def test_text_mismatch_abstains_and_batch_staleness_changes_nothing(fixture):
    app, client, doc = fixture
    client.post(f"/api/documents/{doc['id']}/extract", json={})
    source = import_source(app.state.store, doc["id"], HTML.encode())
    url = f"/api/documents/{doc['id']}/source-math"
    preview = client.get(url).json()
    ids = [p["id"] for p in preview["plan"]]
    before = client.get("/api/export").json()["tables"]
    response = client.post(url + "/apply", json={"source_sha256": "0" * 64, "node_ids": ids})
    assert response.status_code == 409
    assert client.get("/api/export").json()["tables"] == before
    from backend.sources.math_html import enrich

    node = {
        "id": "n",
        "type": "theorem",
        "original_statement": "Theorem 2. A completely unrelated thermodynamic assumption prevents melting of metallic compounds.",
        "statement": "Theorem 2. A different claim.",
        "notes": "",
    }
    recovered, report = enrich([node], [], source)
    assert not report["applied"] and report["skipped"][0]["reason"] == "source_text_mismatch"


def test_download_does_not_follow_redirects_or_fetch_unbounded_payload(monkeypatch):
    from backend.sources.math_html import download_source

    real = httpx.Client
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://example.invalid/secret"})

    monkeypatch.setattr(
        "backend.sources.math_html.httpx.Client",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    with pytest.raises(ValueError, match="unavailable"):
        download_source(ID)
    assert calls == ["https://arxiv.org/html/" + ID]


def test_structured_scripts_roots_and_upright_functions():
    markup = "<math><mrow><mi>exp</mi><mo>(</mo><msup><mi>x</mi><mfrac><mn>3</mn><mn>2</mn></mfrac></msup><mo>+</mo><msqrt><msub><mi>n</mi><mi>i</mi></msub></msqrt><mo>)</mo></mrow></math>"
    parser = Tree()
    parser.feed(markup)
    latex = mathml(next(descendants(parser.root)))
    assert r"\operatorname{exp}" in latex
    assert r"{x}^{\frac{3}{2}}" in latex
    assert r"\sqrt{{n}_{i}}" in latex


def test_thin_nonzero_fraction_retains_its_bar():
    parser = Tree()
    parser.feed('<math><mfrac linethickness="0.05pt"><mi>n</mi><mi>k</mi></mfrac></math>')
    assert mathml(next(descendants(parser.root))) == r"\frac{n}{k}"


def test_matrix_fences_stretch_with_the_structured_contents():
    parser = Tree()
    parser.feed(
        "<math><mrow><mo>[</mo><mtable><mtr><mtd><mi>x</mi></mtd></mtr><mtr><mtd><mi>y</mi></mtd></mtr></mtable><mo>]</mo></mrow></math>"
    )
    latex = mathml(next(descendants(parser.root)))
    assert latex.startswith(r"\left[") and latex.endswith(r"\right]") and r"\begin{matrix}" in latex


def test_a_changed_pdf_cannot_inherit_an_old_source_match(fixture):
    app, client, doc = fixture
    path = app.state.store.root / "documents" / f"{doc['id']}.pdf"
    path.write_bytes(path.read_bytes() + b"\n% changed bytes")
    with pytest.raises(ValueError, match="Reimport"):
        import_source(app.state.store, doc["id"], HTML.encode())
    assert load_source(app.state.store, doc["id"]) is None
