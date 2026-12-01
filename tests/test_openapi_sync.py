"""Verify OpenAPI TypeScript codegen sync and unified QA CLI entrypoints."""

import subprocess
import sys
import tempfile
from pathlib import Path

from backend.core.models import NodeType, Relationship
from backend.main import create_app

ROOT = Path(__file__).resolve().parents[1]


def test_generated_api_types_match_backend_models():
    generated = ROOT / "frontend/src/api.generated.ts"
    assert generated.exists(), "Run `npm run codegen:types` to generate frontend/src/api.generated.ts"
    text = generated.read_text()

    with tempfile.TemporaryDirectory(prefix="axiom-oa-sync-") as temporary:
        schema = create_app(Path(temporary) / "data").openapi()

    for name in (
        "Anchor",
        "Edit",
        "Evaluations",
        "ExtractionRequest",
        "Knowledge",
        "ManualNode",
        "NodePresentation",
        "NodeType",
        "Relationship",
        "Review",
    ):
        assert name in schema["components"]["schemas"]
        assert f"{name}:" in text

    for kind in NodeType:
        assert f'"{kind.value}"' in text

    for relation in Relationship:
        assert f'"{relation.value}"' in text


def test_unified_qa_cli_help_succeeds():
    script = ROOT / "scripts/qa/verify.py"
    assert script.exists()
    for args in (["--help"], ["serve", "--help"], ["verify-install", "--help"], ["audit-upgrade", "--help"]):
        proc = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)  # noqa: S603
        assert proc.returncode == 0, proc.stderr
