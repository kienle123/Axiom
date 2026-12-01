import io
import tarfile

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.sources.tex import parse_tex

ARXIV_ID = "1234.56789v1"
LEMMA = "The ordered sequence remains uniformly bounded on every compact interval."
THEOREM = "The partial sums admit a uniform finite bound along the full sequence."
SUFFIX = "the ordered sequence has a uniform bound on this interval."
TEX = rf"""
\newtheorem{{lem}}{{Lemma}}
\begin{{document}}
\begin{{lem}}\label{{lem:bound}} {LEMMA}\end{{lem}}
\begin{{theorem}}\label{{thm:main}} {THEOREM}\end{{theorem}}
\begin{{proof}}
By Lemma~\ref{{lem:bound}}, {SUFFIX}
\end{{proof}}
\end{{document}}
""".encode()


def test_opt_in_tex_import_recovers_a_pdf_backed_link_and_allows_baseline(tmp_path, monkeypatch):
    app = create_app(tmp_path / "workspace")
    client = TestClient(app)
    lines = [
        "Synthetic dependency fixture",
        f"arXiv:{ARXIV_ID}",
        "Lemma 1. " + LEMMA,
        "Theorem 2. " + THEOREM,
        "Proof. By Lemma ?, " + SUFFIX + " QED.",
    ]
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, line in enumerate(lines):
            page.insert_textbox(pymupdf.Rect(40, 40 + i * 55, 550, 85 + i * 55), line, fontsize=10)
        upload = client.post("/api/documents", files={"file": ("test.pdf", pdf.tobytes(), "application/pdf")})
    upload.raise_for_status()
    url = "/api/documents/" + upload.json()["id"]
    calls = []
    monkeypatch.setattr("backend.sources.tex.download_tex", lambda identity: calls.append(identity) or TEX)
    before = client.get("/api/export").json()["tables"]
    assert client.post(url + "/source-tex", json={}).status_code == 422
    assert not calls
    imported = client.post(url + "/source-tex", json={"allow_download": True})
    imported.raise_for_status()
    assert calls == [ARXIV_ID]
    assert client.get("/api/export").json()["tables"] == before
    assert client.get(url + "/source-math").json()["tex"]["source"]["uses"] == 1

    baseline = client.post(url + "/extract", json={"use_tex_references": False})
    baseline.raise_for_status()
    candidate = client.post(url + "/extract", json={})
    candidate.raise_for_status()
    assert calls == [ARXIV_ID]
    assert candidate.json()["count"] == baseline.json()["count"]
    assert candidate.json()["edges"] == baseline.json()["edges"] + 1
    assert candidate.json()["source_tex"]["edges_added"] == 1
    graph = client.get("/api/graph").json()
    edge = next(edge for edge in graph["edges"] if "Explicit TeX reference" in edge.get("rationale", ""))
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert edge["candidate"] and edge["type"] == "requires"
    assert nodes[edge["source"]]["type"] == "proof"
    assert nodes[edge["target"]]["type"] == "lemma"
    assert edge["anchors"][0]["quote"] == "By Lemma ?, " + SUFFIX


def test_multifile_archive_uses_only_included_text_and_skips_context_only():
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        files = {
            "main.tex": TEX.replace(b"\\begin{proof}", b"\\input{appendix}\n\\begin{proof}"),
            "appendix.tex": b"\\begin{proof} Compare Lemma~\\ref{lem:bound}, "
            + SUFFIX.encode()
            + b" \\end{proof}",
            "unused.tex": b"\\begin{lemma}\\label{lem:bound} ignored \\end{lemma}",
        }
        for name, content in files.items():
            header = tarfile.TarInfo(name)
            header.size = len(content)
            archive.addfile(header, io.BytesIO(content))
    result = parse_tex(stream.getvalue())
    assert list(result["targets"]) == ["lem:bound", "thm:main"]
    assert [use["label"] for use in result["uses"]] == ["lem:bound"]


@pytest.mark.parametrize("ambiguous", [False, True])
def test_nested_main_can_include_supplement_by_archive_root_path(ambiguous):
    stream = io.BytesIO()
    preamble, body = TEX.split(rb"\begin{document}", 1)
    supplement, _ = body.split(rb"\end{document}", 1)
    files = {
        "paper/main.tex": preamble + rb"\begin{document}\input{paper/supplement}\end{document}",
        "paper/supplement.tex": supplement,
    }
    if ambiguous:
        files["paper/paper/supplement.tex"] = b"Unrelated text."
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, content in files.items():
            header = tarfile.TarInfo(name)
            header.size = len(content)
            archive.addfile(header, io.BytesIO(content))
    if ambiguous:
        with pytest.raises(ValueError, match="Ambiguous TeX include"):
            parse_tex(stream.getvalue())
    else:
        parsed = parse_tex(stream.getvalue())
        assert set(parsed["targets"]) == {"lem:bound", "thm:main"}
        assert [use["label"] for use in parsed["uses"]] == ["lem:bound"]


def test_literal_reference_wrapper_resolves_but_redefinition_abstains():
    alias = rb"\newcommand{\lemref}[1]{\hyperref[lem:#1]{Lemma~\ref*{lem:#1}}}"
    wrapped = alias + b"\n" + TEX.replace(rb"Lemma~\ref{lem:bound}", rb"\lemref{bound}")
    assert [use["label"] for use in parse_tex(wrapped)["uses"]] == ["lem:bound"]
    redefined = rb"\renewcommand{\lemref}[1]{Something else}" + b"\n" + wrapped
    assert not parse_tex(redefined)["uses"]


def test_first_class_tex_parses_header_links_multiref_proofs_and_will_future(tmp_path):
    tex = rb"""
    \newtheorem{lemma}{Lemma}
    \newtheorem{theorem}{Theorem}
    \begin{document}
    \begin{theorem}[Informal; formalized in \ref{thm:formal}]\label{thm:inf}
    An informal exponential speedup holds across structured instances.
    \end{theorem}
    \begin{lemma}\label{lem:a} The first supporting uniform estimate holds across instances.\end{lemma}
    \begin{lemma}\label{lem:b} The second supporting uniform estimate holds across instances.\end{lemma}
    \begin{theorem}\label{thm:formal} The formal exponential speedup statement holds uniformly across instances.\end{theorem}
    \begin{proof}[Proof of \cref{thm:formal}]
    We will make use of \cref{lem:a,lem:b} to prove the uniform bound.
    We do not use \ref{lem:b} in future work.
    \end{proof}
    \end{document}
    """
    parsed = parse_tex(tex)
    assert {"source_label": "thm:inf", "target_label": "thm:formal", "reverse": False} in parsed[
        "header_links"
    ]
    proof = parsed["proofs"][0]
    assert proof["goal_labels"] == ["thm:formal"]
    assert set(proof["premise_labels"]) == {"lem:a", "lem:b"}

    from backend.core.models import Anchor, ExtractedEdge, ExtractedNode, Extraction, NodeType
    from backend.sources.tex import add_tex_edges

    ext = Extraction(
        paper_kind="proof",
        understanding="Test",
        nodes=[
            ExtractedNode(
                key="u0",
                type=NodeType.theorem,
                statement="Theorem 1 (Informal). An informal exponential speedup holds across structured instances.",
                original_statement="Theorem 1 (Informal). An informal exponential speedup holds across structured instances.",
                anchors=[
                    Anchor(
                        passage_id="p0",
                        quote="Theorem 1 (Informal). An informal exponential speedup holds across structured instances.",
                    )
                ],
                interpretation="author_assertion",
                conditions="unknown",
                assumptions=[],
            ),
            ExtractedNode(
                key="u1",
                type=NodeType.lemma,
                statement="Lemma 1. The first supporting uniform estimate holds across instances.",
                original_statement="Lemma 1. The first supporting uniform estimate holds across instances.",
                anchors=[
                    Anchor(
                        passage_id="p1",
                        quote="Lemma 1. The first supporting uniform estimate holds across instances.",
                    )
                ],
                interpretation="author_assertion",
                conditions="unknown",
                assumptions=[],
            ),
            ExtractedNode(
                key="u2",
                type=NodeType.lemma,
                statement="Lemma 2. The second supporting uniform estimate holds across instances.",
                original_statement="Lemma 2. The second supporting uniform estimate holds across instances.",
                anchors=[
                    Anchor(
                        passage_id="p2",
                        quote="Lemma 2. The second supporting uniform estimate holds across instances.",
                    )
                ],
                interpretation="author_assertion",
                conditions="unknown",
                assumptions=[],
            ),
            ExtractedNode(
                key="u3",
                type=NodeType.theorem,
                statement="Theorem 2. The formal exponential speedup statement holds uniformly across instances.",
                original_statement="Theorem 2. The formal exponential speedup statement holds uniformly across instances.",
                anchors=[
                    Anchor(
                        passage_id="p3",
                        quote="Theorem 2. The formal exponential speedup statement holds uniformly across instances.",
                    )
                ],
                interpretation="author_assertion",
                conditions="unknown",
                assumptions=[],
            ),
            ExtractedNode(
                key="u4",
                type=NodeType.proof,
                statement="Proof. We will make use of the estimates to prove the uniform bound.",
                original_statement="Proof. We will make use of the estimates to prove the uniform bound.",
                anchors=[
                    Anchor(
                        passage_id="p4",
                        quote="Proof. We will make use of the estimates to prove the uniform bound.",
                    )
                ],
                interpretation="author_assertion",
                conditions="unknown",
                assumptions=[],
            ),
        ],
        edges=[
            ExtractedEdge(
                source_key="u3",
                target_key="u4",
                type="proved_by",
                rationale="Adjacent proof",
                anchors=[
                    Anchor(
                        passage_id="p4", quote="Proof. We will make use of the estimates to prove the bound."
                    )
                ],
            )
        ],
        limitations=[],
    )
    updated, report = add_tex_edges(ext, {**parsed, "arxiv_id": ARXIV_ID, "sha256": "0" * 64})
    assert report["proofs_matched"] == 1
    assert report["header_links_added"] == 1
    assert any(
        e.source_key == "u0" and e.target_key == "u3" and e.type == "derived_from" for e in updated.edges
    )
    proof_reqs = {e.target_key for e in updated.edges if e.source_key == "u4" and e.type == "requires"}
    assert proof_reqs == {"u1", "u2"}
