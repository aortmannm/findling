"""The built-in model, downloaded on first run (about 280 MB): `uv run pytest -m model`."""

import math
from pathlib import Path

import pytest

from findling.embed.builtin import FLOAT32_MODEL, BuiltinEmbedder

pytestmark = pytest.mark.model


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


@pytest.fixture(scope="module")
def embedder() -> BuiltinEmbedder:
    cache = Path.home() / ".cache" / "findling-test-models"
    return BuiltinEmbedder(BuiltinEmbedder.Config(cache_dir=cache))


def test_default_model_has_768_dimensions(embedder: BuiltinEmbedder) -> None:
    assert embedder.dimensions == 768


def test_an_english_query_finds_the_german_note(embedder: BuiltinEmbedder) -> None:
    query = embedder.embed_query("fork settings")
    match, other = embedder.embed_documents(
        ["Federgabel Einstellungen: Luftdruck 80 psi", "Rezept für Apfelkuchen mit Zimt"]
    )
    assert cosine(query, match) > cosine(query, other)


def test_a_released_model_loads_again_on_the_next_use(embedder: BuiltinEmbedder) -> None:
    before = embedder.embed_query("Stromrechnung")
    model_dir = embedder.model_dir
    embedder.release()
    assert embedder._session is None
    assert embedder.model_dir == model_dir  # serving the model's files needs no session
    assert embedder._session is None
    assert embedder.embed_query("Stromrechnung") == before


def test_the_session_sleeps_instead_of_spinning_when_idle(embedder: BuiltinEmbedder) -> None:
    embedder.embed_query("load the model")
    options = embedder._model.model.model.get_session_options()
    assert options.get_session_config_entry("session.intra_op.allow_spinning") == "0"


def test_the_default_is_the_int8_model_with_its_own_id(embedder: BuiltinEmbedder) -> None:
    # A different id than the float32 model: an installation that used it re-indexes once.
    float32 = BuiltinEmbedder(BuiltinEmbedder.Config(model=FLOAT32_MODEL))
    assert embedder.id != float32.id
    assert embedder.model_dir.joinpath("onnx", "model_quantized.onnx").is_file()
