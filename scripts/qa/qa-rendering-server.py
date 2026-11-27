"""Clone a library into temporary storage for extraction and rendering checks.

Only the temporary copy is served/written. No Drive calls or model requests.
"""

import argparse
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import uvicorn

from backend.backups import build_archive
from backend.main import create_app
from backend.run import workspace_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-data", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--output", type=Path, default=Path("output/rendering-audit"))
    args = parser.parse_args()
    os.umask(0o077)
    root = Path(tempfile.mkdtemp(prefix="axiom-rendering-qa-"))
    archive = root / "source-snapshot.zip"
    build_archive(args.source_data, archive)
    script = Path(__file__).resolve().parents[1] / "backup_workspace.py"
    spec = importlib.util.spec_from_file_location("axiom_restore", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.extract_verified(archive, root / "data")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "qa-workspace.json").write_text(
        json.dumps({"workspace": str(root / "data"), "port": args.port}, indent=2) + "\n"
    )
    with workspace_lock(root / "data"):
        uvicorn.run(create_app(root / "data"), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
