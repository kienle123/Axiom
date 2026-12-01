"""The published Sentence Transformer, run from pinned, local ONNX files."""

import hashlib
import importlib.util
import os
import platform
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
TOKEN_LIMIT = 256  # Includes the two BERT special tokens.
DIMENSIONS = 384
BATCH_SIZE = 4
RECIPE = "wordpiece256-overlap32-mean-l2-v1"
_SETUP_LOCK = threading.Lock()


class SemanticUnavailable(RuntimeError):
    """An optional dependency or local model file could not be used."""


@dataclass(frozen=True)
class Asset:
    path: str
    size: int
    sha256: str

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]

    def valid(self, directory):
        file = directory / self.name
        if not file.is_file() or file.stat().st_size != self.size:
            return False
        with file.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == self.sha256


TOKENIZER = Asset(
    "tokenizer.json", 466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"
)
ARM64 = Asset(
    "onnx/model_qint8_arm64.onnx",
    23026053,
    "4278337fd0ff3c68bfb6291042cad8ab363e1d9fbc43dcb499fe91c871902474",
)
AVX2 = Asset(
    "onnx/model_quint8_avx2.onnx",
    23046789,
    "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
)


def architecture_asset():
    return {"arm64": ARM64, "aarch64": ARM64, "x86_64": AVX2, "amd64": AVX2}.get(platform.machine().lower())


def model_directory(root):
    configured = os.environ.get("AXIOM_SEMANTIC_MODEL_DIR")
    return Path(configured).expanduser() if configured else root / "models" / "all-MiniLM-L6-v2" / REVISION


def model_status(directory):
    asset = architecture_asset()
    files = (TOKENIZER, asset) if asset else ()
    supported = bool(asset) and all(
        importlib.util.find_spec(name) is not None for name in ("onnxruntime", "tokenizers", "numpy")
    )
    try:
        ready = supported and all(file.valid(directory) for file in files)
    except OSError:
        ready = False
    return {
        "model": MODEL,
        "ready": ready,
        "supported": supported,
        "file": asset.name if asset else None,
        "download_bytes": sum(file.size for file in files),
    }


def install_model(directory):
    """Explicit setup only. Sends no paper data and verifies every downloaded byte."""
    import httpx

    status = model_status(directory)
    if not status["supported"]:
        raise SemanticUnavailable("MiniLM requires a supported CPU and the Axiom ONNX runtime dependencies.")
    asset = architecture_asset()
    from urllib.parse import urljoin, urlsplit

    def is_allowed_hf_url(candidate: str) -> bool:
        parts = urlsplit(candidate)
        host = (parts.hostname or "").lower()
        return parts.scheme == "https" and (
            host in {"huggingface.co", "hf.co"} or host.endswith((".huggingface.co", ".hf.co"))
        )

    with _SETUP_LOCK:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Hugging Face may redirect its fixed artifact URLs to its CDN.
        with httpx.Client(follow_redirects=False, timeout=45, trust_env=False) as client:
            for file in (TOKENIZER, asset):
                if file.valid(directory):
                    continue
                temp = None
                try:
                    url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{file.path}"
                    digest = hashlib.sha256()
                    size = 0
                    with tempfile.NamedTemporaryFile(
                        dir=directory, prefix=".download-", delete=False
                    ) as target:
                        temp = Path(target.name)
                        hop_url = url
                        for _ in range(5):
                            if not is_allowed_hf_url(hop_url):
                                raise SemanticUnavailable(
                                    "Blocked unsafe redirect host during MiniLM download."
                                )
                            with client.stream("GET", hop_url) as response:
                                if response.status_code in (301, 302, 303, 307, 308):
                                    location = response.headers.get("location", "")
                                    if not location:
                                        raise SemanticUnavailable("Empty redirect during MiniLM download.")
                                    hop_url = urljoin(hop_url, location)
                                    continue
                                response.raise_for_status()
                                for block in response.iter_bytes(1 << 18):
                                    size += len(block)
                                    if size > file.size:
                                        raise SemanticUnavailable(
                                            "MiniLM download exceeded its expected size."
                                        )
                                    digest.update(block)
                                    target.write(block)
                                break
                        else:
                            raise SemanticUnavailable("Too many redirects during MiniLM download.")
                    if size != file.size or digest.hexdigest() != file.sha256:
                        raise SemanticUnavailable("MiniLM download did not match the published artifact.")
                    temp.replace(directory / file.name)
                except httpx.HTTPError as exc:
                    raise SemanticUnavailable(
                        "Could not download MiniLM from Hugging Face. Try setup again while online."
                    ) from exc
                finally:
                    if temp is not None:
                        temp.unlink(missing_ok=True)
    return model_status(directory)


class SetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow_download: bool = False


def register_semantic_setup(app, store):
    directory = model_directory(store.root)

    @app.get("/api/semantic-model")
    def status():
        return model_status(directory)

    @app.post("/api/semantic-model")
    def setup(body: SetupRequest):
        if not body.allow_download:
            raise HTTPException(422, "Choose Download MiniLM to allow the one-time model download.")
        try:
            return install_model(directory)
        except SemanticUnavailable as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(422, "Could not write the local MiniLM files.") from exc


class Encoder:
    """WordPiece windows with source offsets. Model weights are opened on first inference."""

    def __init__(self, directory, asset=None):
        self.directory = directory
        self.asset = asset or architecture_asset()
        if self.asset is None or not all(file.valid(directory) for file in (TOKENIZER, self.asset)):
            raise SemanticUnavailable(
                "The local MiniLM files are missing or damaged. Run model setup to download or repair them."
            )
        from tokenizers import Tokenizer

        self.tokenizer = Tokenizer.from_file(str(directory / TOKENIZER.name))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=TOKEN_LIMIT, stride=32)
        self.session = None
        self.identity = f"{self.asset.sha256}:{TOKENIZER.sha256}:{RECIPE}"

    def windows(self, text):
        encoding = self.tokenizer.encode(text)
        for window in (encoding, *encoding.overflowing):
            offsets = [
                offset
                for offset, special in zip(window.offsets, window.special_tokens_mask)
                if not special and offset[1] > offset[0]
            ]
            if offsets:
                yield offsets[0][0], offsets[-1][1], window.ids

    def embed(self, inputs):
        import numpy as np
        import onnxruntime as ort

        if not 0 < len(inputs) <= BATCH_SIZE or max(map(len, inputs)) > TOKEN_LIMIT:
            raise ValueError("MiniLM batch exceeds its token or item limit.")
        if self.session is None:
            ort.disable_telemetry_events()
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            self.session = ort.InferenceSession(
                str(self.directory / self.asset.name), options, providers=["CPUExecutionProvider"]
            )
            self.inputs = {item.name for item in self.session.get_inputs()}
        shape = (len(inputs), max(map(len, inputs)))
        ids = np.zeros(shape, dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, tokens in enumerate(inputs):
            ids[i, : len(tokens)] = tokens
            mask[i, : len(tokens)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        (tokens,) = self.session.run(["last_hidden_state"], feed)
        # The ONNX export returns token embeddings. Use the model's masked mean and L2 normalization.
        vectors = (tokens * mask[..., None].astype(np.float32)).sum(axis=1) / mask.sum(
            axis=1, dtype=np.float32
        )[:, None]
        vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
        if vectors.shape != (len(inputs), DIMENSIONS) or not np.isfinite(vectors).all():
            raise SemanticUnavailable("MiniLM returned an unexpected embedding.")
        return vectors
