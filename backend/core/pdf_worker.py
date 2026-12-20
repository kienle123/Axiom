"""Env-scrubbed, resource-capped subprocess isolation for untrusted PDF parsing and rendering."""

from __future__ import annotations

import functools
import json
import math
import os
import resource
import subprocess
import sys
import threading
from pathlib import Path

import psutil

from .locations import PROJECT_ROOT

MAX_RENDER_PIXELS = 16_000_000
MAX_PAGE_DIMENSION_PT = 200_000.0
WORKER_TIMEOUT_SECONDS = 35
WORKER_CPU_LIMIT_SECONDS = 30
WORKER_FSIZE_LIMIT_BYTES = 64 * 1024 * 1024
WORKER_NOFILE_LIMIT = 128
WORKER_AS_LIMIT_BYTES = 2 * 1024 * 1024 * 1024
WORKER_RSS_LIMIT_BYTES = 1024 * 1024 * 1024
SANDBOX_EXEC_BIN = "/usr/bin/sandbox-exec"


def scrubbed_worker_env() -> dict[str, str]:
    """Build a minimal environment stripped of API keys, auth tokens, proxies, and user site packages."""
    return {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(PROJECT_ROOT),
    }


def compute_clamped_scale(
    width: float,
    height: float,
    requested_scale: float = 1.5,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> float:
    """Validate PDF page dimensions and clamp render scale to at most max_pixels."""
    values = (width, height, requested_scale)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in values):
        raise ValueError("Invalid PDF page dimensions")
    if max(width, height) > MAX_PAGE_DIMENSION_PT or max_pixels < 1:
        raise ValueError("Invalid PDF page dimensions")
    scaled_pixels = (width * requested_scale) * (height * requested_scale)
    if scaled_pixels <= max_pixels:
        return float(requested_scale)
    return math.sqrt(max_pixels / (width * height)) * (1.0 - 1e-6)


def _set_limit(res: int, target: int) -> None:
    try:
        _, cur_hard = resource.getrlimit(res)
        bounded = target if cur_hard == resource.RLIM_INFINITY else min(target, cur_hard)
        resource.setrlimit(res, (bounded, bounded))
    except (ValueError, OSError):
        pass


def _apply_resource_limits() -> None:
    _set_limit(resource.RLIMIT_CPU, WORKER_CPU_LIMIT_SECONDS)
    _set_limit(resource.RLIMIT_FSIZE, WORKER_FSIZE_LIMIT_BYTES)
    _set_limit(resource.RLIMIT_NOFILE, WORKER_NOFILE_LIMIT)
    _set_limit(resource.RLIMIT_AS, WORKER_AS_LIMIT_BYTES)


def _seatbelt_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _unique_path_variants(paths: list[Path]) -> list[str]:
    seen: list[str] = []
    for raw in paths:
        for variant in (raw, raw.resolve()):
            text = str(variant)
            if text not in seen:
                seen.append(text)
    return seen


def build_seatbelt_profile(allowed_read_paths: list[Path] | None = None) -> str:
    """Build a macOS Seatbelt profile denying network access, writes, and unrelated user reads."""
    home = Path.home()
    runtime_dirs = [
        PROJECT_ROOT,
        Path(sys.prefix),
        Path(sys.base_prefix),
        Path(sys.executable).resolve().parent.parent,
    ]
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        '(deny file-write* (subpath "/"))',
    ]
    for home_variant in _unique_path_variants([home]):
        rules.append(f'(deny file-read* (subpath "{_seatbelt_escape(home_variant)}"))')
    rules.append("(allow file-read-metadata)")
    for runtime_dir in _unique_path_variants(runtime_dirs):
        rules.append(f'(allow file-read* (subpath "{_seatbelt_escape(runtime_dir)}"))')
    for exe_path in _unique_path_variants([Path(sys.executable)]):
        rules.append(f'(allow file-read* (literal "{_seatbelt_escape(exe_path)}"))')
    for sensitive_env in _unique_path_variants([PROJECT_ROOT / ".env"]):
        rules.append(f'(deny file-read* (literal "{_seatbelt_escape(sensitive_env)}"))')
    for sensitive_data in _unique_path_variants([PROJECT_ROOT / "data"]):
        rules.append(f'(deny file-read* (subpath "{_seatbelt_escape(sensitive_data)}"))')
    for target in _unique_path_variants(list(allowed_read_paths or [])):
        rules.append(f'(allow file-read* (literal "{_seatbelt_escape(target)}"))')
    return "\n".join(rules)


@functools.lru_cache(maxsize=1)
def _seatbelt_usable() -> bool:
    if sys.platform != "darwin" or not Path(SANDBOX_EXEC_BIN).is_file():
        return False
    if os.getenv("AXIOM_DISABLE_PDF_SEATBELT") == "1":
        return False
    try:
        probe = subprocess.run(  # noqa: S603
            [SANDBOX_EXEC_BIN, "-p", "(version 1)(allow default)", "/usr/bin/true"],
            capture_output=True,
            check=False,
            timeout=3,
        )
        return probe.returncode == 0
    except OSError:
        return False


def _run_worker(
    args: list[str],
    *,
    stdin_bytes: bytes | None = None,
    read_paths: list[Path] | None = None,
    timeout: int = WORKER_TIMEOUT_SECONDS,
    rss_limit: int = WORKER_RSS_LIMIT_BYTES,
) -> bytes:
    command = [sys.executable, "-m", "backend.core.pdf_worker", *args]
    if _seatbelt_usable():
        command = [SANDBOX_EXEC_BIN, "-p", build_seatbelt_profile(read_paths), *command]
    proc = subprocess.Popen(  # noqa: S603
        command,
        env=scrubbed_worker_env(),
        cwd=str(PROJECT_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    rss_exceeded = threading.Event()
    stop_event = threading.Event()

    def _watch_rss() -> None:
        while not stop_event.is_set() and proc.poll() is None:
            try:
                rss = psutil.Process(proc.pid).memory_info().rss
                if rss > rss_limit:
                    rss_exceeded.set()
                    proc.kill()
                    return
            except psutil.Error:
                return
            stop_event.wait(0.05)

    watchdog = threading.Thread(target=_watch_rss, daemon=True)
    watchdog.start()
    try:
        stdout, stderr = proc.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        raise ValueError("PDF processing timed out") from exc
    finally:
        stop_event.set()
        watchdog.join(timeout=0.5)

    if proc.returncode != 0:
        if rss_exceeded.is_set():
            raise ValueError("PDF processing exceeded memory limit")
        err_text = stderr.decode("utf-8", errors="replace").strip()
        for line in reversed(err_text.splitlines()):
            if line.startswith("VALUE_ERROR:"):
                raise ValueError(line.removeprefix("VALUE_ERROR:").strip())
        raise ValueError("PDF processing failed in isolated worker")
    return stdout


def _decode_worker_json(output: bytes) -> dict:
    try:
        return json.loads(output.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("PDF worker returned unreadable output") from exc


def run_parse_pdf(content: bytes, filename: str) -> dict:
    """Parse PDF bytes inside an isolated worker subprocess."""
    output = _run_worker(["parse", filename], stdin_bytes=content, read_paths=None)
    return _decode_worker_json(output)


def run_render_page(pdf_path: Path, page: int, *, scale: float = 1.5) -> bytes:
    """Render one PDF page to PNG inside an isolated worker subprocess."""
    return _run_worker(
        ["render", str(pdf_path), str(int(page)), str(float(scale))],
        read_paths=[pdf_path],
    )


def run_detect_arxiv_id(pdf_path: Path) -> str | None:
    """Detect an arXiv identifier from the opening pages inside an isolated worker subprocess."""
    output = _run_worker(["detect-arxiv", str(pdf_path)], read_paths=[pdf_path])
    payload = _decode_worker_json(output)
    return payload.get("arxiv_id")


def _silence_mupdf() -> None:
    import pymupdf

    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)


def _worker_main(argv: list[str]) -> int:
    # Reserve fd 1 exclusively for protocol output so C-level MuPDF logs on stdout cannot corrupt JSON/PNG bytes.
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _apply_resource_limits()
    if len(argv) < 2:
        os.close(protocol_fd)
        sys.stderr.write("VALUE_ERROR:Invalid worker arguments\n")
        return 2
    mode = argv[1]
    try:
        with os.fdopen(protocol_fd, "wb") as protocol_out:
            if mode == "parse":
                if len(argv) != 3:
                    raise ValueError("Invalid parse arguments")
                _silence_mupdf()
                from .parsing import _parse_pdf_in_process

                content = sys.stdin.buffer.read()
                result = _parse_pdf_in_process(content, argv[2])
                protocol_out.write(json.dumps(result).encode("utf-8"))
                protocol_out.flush()
                return 0

            if mode == "render":
                if len(argv) != 5:
                    raise ValueError("Invalid render arguments")
                _silence_mupdf()
                import pymupdf

                pdf_path = Path(argv[2])
                page_num = int(argv[3])
                requested_scale = float(argv[4])
                with pymupdf.open(pdf_path) as document:
                    if page_num < 1 or page_num > len(document):
                        raise ValueError("Page not found")
                    page = document[page_num - 1]
                    clamped_scale = compute_clamped_scale(
                        page.rect.width,
                        page.rect.height,
                        requested_scale,
                        MAX_RENDER_PIXELS,
                    )
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(clamped_scale, clamped_scale), alpha=False)
                    if pix.width * pix.height > MAX_RENDER_PIXELS:
                        raise ValueError("Rendered page exceeds pixel ceiling")
                    protocol_out.write(pix.tobytes("png"))
                    protocol_out.flush()
                return 0

            if mode == "detect-arxiv":
                if len(argv) != 3:
                    raise ValueError("Invalid detect-arxiv arguments")
                _silence_mupdf()
                import pymupdf

                from ..sources.math_html import ARXIV

                with pymupdf.open(Path(argv[2])) as pdf:
                    text = " ".join(pdf[i].get_text() for i in range(min(2, len(pdf))))
                ids = set(ARXIV.findall(text))
                arxiv_id = next(iter(ids)) if len(ids) == 1 else None
                protocol_out.write(json.dumps({"arxiv_id": arxiv_id}).encode("utf-8"))
                protocol_out.flush()
                return 0

            raise ValueError(f"Unknown PDF worker mode: {mode}")
    except ValueError as exc:
        sys.stderr.write(f"VALUE_ERROR:{exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(_worker_main(sys.argv))
