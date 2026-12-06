"""Small, local ONNX embedding encoder used by the desktop runtime.

The shipped model is a quantized BGE-small Chinese encoder.  It deliberately
uses only ``onnxruntime`` and ``tokenizers`` at runtime so desktop builds do
not need PyTorch or sentence-transformers.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Sequence

import numpy as np


MODEL_ID = "BAAI/bge-small-zh-v1.5"
MODEL_REPOSITORY = "Xenova/bge-small-zh-v1.5"
# Full Hugging Face commit hash: pin model/tokenizer compatibility for
# reproducible release builds rather than following the mutable ``main`` ref.
MODEL_REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
MODEL_PROFILE = "bge-small-zh-v1.5-onnx-int8-v1"
MODEL_DIMENSION = 512
MODEL_MAX_LENGTH = 512
MODEL_FILE = "onnx/model_int8.onnx"
MODEL_SHA256 = "b9837c19ce154ff0726d398ee77abbc03a7faf0476c6f93016c84e531be7ebb5"
MANIFEST_FILE = "chaco_embedding.json"

_MODEL_FILES = (
    "config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
    MODEL_FILE,
)


def embedding_manifest() -> dict[str, Any]:
    return {
        "format": "chaco-onnx-embedding",
        "format_version": 1,
        "profile": MODEL_PROFILE,
        "model_id": MODEL_ID,
        "source_repository": MODEL_REPOSITORY,
        "source_revision": MODEL_REVISION,
        "model_file": MODEL_FILE,
        "model_sha256": MODEL_SHA256,
        "dimension": MODEL_DIMENSION,
        "max_length": MODEL_MAX_LENGTH,
        "pooling": "cls",
        "normalize": True,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_onnx_embedding_model(model_dir: Path) -> bool:
    manifest_path = model_dir / MANIFEST_FILE
    model_path = model_dir / MODEL_FILE
    if not manifest_path.is_file() or not model_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        manifest.get("profile") == MODEL_PROFILE
        and manifest.get("source_revision") == MODEL_REVISION
        and int(manifest.get("dimension") or 0) == MODEL_DIMENSION
        and manifest.get("model_sha256") == MODEL_SHA256
        and _sha256(model_path) == MODEL_SHA256
    )


def _download_file(relative_path: str, target: Path) -> None:
    import requests

    url = f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/{relative_path}"
    target.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(
        url,
        stream=True,
        timeout=(15, 300),
        headers={"User-Agent": "Chaco-Supervisor/desktop-embedding"},
    )
    response.raise_for_status()
    with target.open("wb") as stream:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                stream.write(chunk)


def ensure_onnx_embedding_model(model_dir: Path, *, allow_download: bool = True) -> Path:
    """Return a verified model directory, downloading it if no packaged seed exists."""
    if is_onnx_embedding_model(model_dir):
        return model_dir
    if not allow_download:
        raise RuntimeError(f"ONNX embedding model is unavailable at {model_dir}")

    model_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(tempfile.mkdtemp(prefix="chaco-embedding-", dir=str(model_dir.parent)))
    try:
        for relative_path in _MODEL_FILES:
            _download_file(relative_path, staging_root / relative_path)
        downloaded_model = staging_root / MODEL_FILE
        if _sha256(downloaded_model) != MODEL_SHA256:
            raise RuntimeError("downloaded ONNX embedding model failed SHA-256 verification")
        (staging_root / MANIFEST_FILE).write_text(
            json.dumps(embedding_manifest(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if model_dir.exists():
            shutil.rmtree(model_dir)
        os.replace(staging_root, model_dir)
    except Exception:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise
    return model_dir


class OnnxEmbeddingEncoder:
    """SentenceTransformer-compatible subset backed by ONNX Runtime CPU."""

    def __init__(self, model_dir: Path) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if not is_onnx_embedding_model(model_dir):
            raise RuntimeError(f"invalid ONNX embedding model directory: {model_dir}")
        self.model_dir = model_dir
        self.dimension = MODEL_DIMENSION
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=MODEL_MAX_LENGTH)
        self._session = ort.InferenceSession(
            str(model_dir / MODEL_FILE),
            providers=["CPUExecutionProvider"],
        )
        self._input_names = {item.name for item in self._session.get_inputs()}

    def encode(
        self,
        sentences: str | Sequence[str],
        *,
        normalize_embeddings: bool = False,
        **_kwargs: Any,
    ) -> np.ndarray:
        single_sentence = isinstance(sentences, str)
        texts = [sentences] if single_sentence else [str(value or "") for value in sentences]
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)

        encodings = self._tokenizer.encode_batch(texts)
        sequence_length = max(len(item.ids) for item in encodings)
        input_ids = np.zeros((len(encodings), sequence_length), dtype=np.int64)
        attention_mask = np.zeros((len(encodings), sequence_length), dtype=np.int64)
        token_type_ids = np.zeros((len(encodings), sequence_length), dtype=np.int64)
        for index, encoded in enumerate(encodings):
            length = len(encoded.ids)
            input_ids[index, :length] = encoded.ids
            attention_mask[index, :length] = encoded.attention_mask
            token_type_ids[index, :length] = encoded.type_ids

        inputs = {"input_ids": input_ids, "attention_mask": attention_mask}
        if "token_type_ids" in self._input_names:
            inputs["token_type_ids"] = token_type_ids
        hidden_states = np.asarray(self._session.run(None, inputs)[0], dtype=np.float32)
        vectors = hidden_states[:, 0, :]
        # The original sentence-transformers package used a Normalize module,
        # so preserve its output contract even when callers omit this flag.
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors = vectors / np.clip(norms, 1e-12, None)
        return vectors[0] if single_sentence else vectors


__all__ = [
    "MODEL_DIMENSION",
    "MODEL_ID",
    "MODEL_PROFILE",
    "OnnxEmbeddingEncoder",
    "embedding_manifest",
    "ensure_onnx_embedding_model",
    "is_onnx_embedding_model",
]
