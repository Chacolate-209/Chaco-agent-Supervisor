"""Shared embedding model resources.

There is no Docker, SearXNG, or supervisor-side web-search dependency here.
Memory and file retrieval are fully embedded in SQLite.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Optional, Protocol

from server.app.core_tool.core.global_params import EMBEDDING_PATH
from server.app.core_tool.core.main_manager.onnx_embedding import (
    MODEL_DIMENSION,
    MODEL_ID,
    MODEL_PROFILE,
    OnnxEmbeddingEncoder,
    ensure_onnx_embedding_model,
)

logger = logging.getLogger(__name__)


class EmbeddingEncoder(Protocol):
    def encode(self, sentences, *, normalize_embeddings: bool = False, **kwargs): ...


class ResourceManager:
    """Lazy process-wide resources without mandatory external services."""

    _instance: Optional["ResourceManager"] = None
    _instance_lock = threading.Lock()
    _encoder: Optional[EmbeddingEncoder] = None
    _encoder_load_attempted = False
    _encoder_load_error = ""

    EMBEDDING_MODEL = MODEL_ID
    EMBEDDING_PROFILE = MODEL_PROFILE
    EMBEDDING_DIM = MODEL_DIMENSION

    def __new__(cls):
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._encoder_lock = threading.RLock()

    @classmethod
    def get_instance(cls) -> "ResourceManager":
        return cls()

    @staticmethod
    def configure_local_no_proxy(host: str) -> None:
        normalized = str(host or "").strip().lower().strip("[]")
        if normalized not in {"localhost", "127.0.0.1", "::1"}:
            return
        existing = []
        for name in ("NO_PROXY", "no_proxy"):
            existing.extend(item.strip() for item in str(os.getenv(name) or "").split(",") if item.strip())
        if "*" in existing:
            return
        merged = list(dict.fromkeys([*existing, "localhost", "127.0.0.1", "::1"]))
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = ",".join(merged)

    def get_encoder(self) -> EmbeddingEncoder:
        if self._encoder_load_attempted and self._encoder is None:
            raise RuntimeError(self._encoder_load_error or "Embedding model is unavailable")
        if self._encoder is None:
            with self._encoder_lock:
                if self._encoder is None:
                    self._encoder_load_attempted = True
                    try:
                        self._encoder = self._load_embedding_model()
                    except Exception as exc:
                        self._encoder_load_error = f"Embedding model unavailable: {exc}"
                        logger.warning(self._encoder_load_error)
                        raise RuntimeError(self._encoder_load_error) from exc
        return self._encoder

    def _load_embedding_model(self) -> EmbeddingEncoder:
        model_path = Path(EMBEDDING_PATH)
        model_path.mkdir(parents=True, exist_ok=True)
        if not (model_path / "chaco_embedding.json").exists():
            logger.info("Downloading lightweight ONNX embedding model: %s", self.EMBEDDING_MODEL)
        else:
            logger.info("Loading local ONNX embedding model: %s", model_path)
        allow_download = str(os.getenv("CHACO_DISABLE_EMBEDDING_DOWNLOAD") or "").strip().lower() not in {
            "1", "true", "yes", "on",
        }
        model_path = ensure_onnx_embedding_model(model_path, allow_download=allow_download)
        return OnnxEmbeddingEncoder(model_path)

    def cleanup(self) -> None:
        try:
            from server.app.core_tool.core.main_manager.vector_store import local_search_index

            local_search_index.close()
        except Exception:
            pass


resource_manager = ResourceManager.get_instance()
