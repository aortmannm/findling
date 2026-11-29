"""The default embedder: a small multilingual model running in-process on the CPU (ONNX).

No GPU and no model server needed. The model is downloaded once into
``cache_dir`` on first use.
"""

import os
from collections.abc import Sequence
from functools import cached_property
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"

# Models fastembed does not ship a description for: (dimensions, ONNX file in the HF repo).
_EXTRA_MODELS = {"intfloat/multilingual-e5-small": (384, "onnx/model.onnx")}


def _default_prefixes(model: str) -> tuple[str, str]:
    """E5 models are trained with "query: " / "passage: " prefixes and need them."""
    return ("query: ", "passage: ") if "e5" in model.lower() else ("", "")


class BuiltinEmbedder:
    class Config(BaseModel):
        model_config = ConfigDict(extra="forbid")

        model: str = DEFAULT_MODEL
        cache_dir: Path | None = Field(
            None, description="Where the model is stored; default data_dir/models."
        )
        threads: int | None = Field(None, ge=1, description="CPU threads; default: all.")
        batch_size: int = Field(32, ge=1)
        query_prefix: str | None = None
        document_prefix: str | None = None

    def __init__(self, config: Config) -> None:
        self.config = config
        query, document = _default_prefixes(config.model)
        self._query_prefix = query if config.query_prefix is None else config.query_prefix
        self._doc_prefix = document if config.document_prefix is None else config.document_prefix

    @property
    def id(self) -> str:
        return f"builtin:{self.config.model}:{self._query_prefix}|{self._doc_prefix}"

    @cached_property
    def _model(self) -> Any:
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType

        name = self.config.model
        if name in _EXTRA_MODELS and name not in {
            m["model"] for m in TextEmbedding.list_supported_models()
        }:
            dim, onnx_file = _EXTRA_MODELS[name]
            TextEmbedding.add_custom_model(
                model=name,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=name),
                dim=dim,
                model_file=onnx_file,
            )
        cache = self.config.cache_dir or Path("data/models")
        threads = self.config.threads or os.cpu_count() or 1
        return TextEmbedding(name, cache_dir=str(cache), threads=threads)

    @property
    def model_dir(self) -> Path:
        """Where the model's files are on disk (downloads the model if needed)."""
        return Path(self._model.model._model_dir)

    @cached_property
    def dimensions(self) -> int:
        return len(self.embed_query("dimensions probe"))

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        inputs = [self._doc_prefix + t for t in texts]
        return [v.tolist() for v in self._model.embed(inputs, batch_size=self.config.batch_size)]

    def embed_query(self, text: str) -> list[float]:
        vector: list[float] = next(iter(self._model.embed([self._query_prefix + text]))).tolist()
        return vector
