"""The default embedder: a small multilingual model running in-process on the CPU (ONNX).

No GPU and no model server needed. The model is downloaded once into
``cache_dir`` on first use.
"""

import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from findling.embed.cpus import indexing_threads, usable_cpus

#: The default: paraphrase-multilingual-mpnet-base-v2 with int8 weights. Same
#: retrieval quality as the float32 original on the EN/DE benchmark, a third of
#: the CPU time and less than half the memory (docs/BENCHMARKS.md).
DEFAULT_MODEL = "paraphrase-multilingual-mpnet-base-v2-int8"
#: The float32 original, still selectable as ``model``.
FLOAT32_MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"

# Models fastembed does not ship a description for: (dimensions, HF repo, ONNX file).
_EXTRA_MODELS = {
    DEFAULT_MODEL: (
        768,
        "Xenova/paraphrase-multilingual-mpnet-base-v2",
        "onnx/model_quantized.onnx",
    ),
    "intfloat/multilingual-e5-small": (384, "intfloat/multilingual-e5-small", "onnx/model.onnx"),
}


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
        threads: int | None = Field(
            None,
            ge=1,
            description="CPU threads; default: about half the CPUs this process may use.",
        )
        batch_size: int = Field(16, ge=1)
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
            dim, repo, onnx_file = _EXTRA_MODELS[name]
            TextEmbedding.add_custom_model(
                model=name,
                pooling=PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=repo),
                dim=dim,
                model_file=onnx_file,
            )
        cache = self.config.cache_dir or Path("data/models")
        threads = self.config.threads or indexing_threads(usable_cpus())
        with _no_spinning():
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


_session_options_lock = threading.Lock()


@contextmanager
def _no_spinning() -> Iterator[None]:
    """Make the ONNX sessions created inside this block sleep instead of spin when idle.

    ONNX Runtime's worker threads busy-wait between operations by default, which keeps
    cores at 100% around every batch. fastembed builds the session options itself and
    doesn't expose this switch, so its ``SessionOptions`` is swapped for the duration.
    (Sessions run sequentially, so the inter-op pool fastembed sizes is never started.)
    """
    import onnxruntime as ort

    original = ort.SessionOptions

    class QuietSessionOptions(original):  # type: ignore[misc, valid-type]
        def __init__(self) -> None:
            super().__init__()
            self.add_session_config_entry("session.intra_op.allow_spinning", "0")
            self.add_session_config_entry("session.inter_op.allow_spinning", "0")

    with _session_options_lock:
        ort.SessionOptions = QuietSessionOptions
        try:
            yield
        finally:
            ort.SessionOptions = original
