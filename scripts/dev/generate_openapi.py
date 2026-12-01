"""Emit FastAPI OpenAPI JSON without touching any real user workspace."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional file path to write JSON schema.")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="axiom-openapi-") as temporary:
        app = create_app(Path(temporary) / "data")
        payload = json.dumps(app.openapi(), indent=2) + "\n"

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload)
    else:
        sys.stdout.write(payload)


if __name__ == "__main__":
    main()
