"""The built-in model, downloaded on first run (about 1 GB): `uv run pytest -m model`."""

import math
from pathlib import Path

import pytest

from findling.embed.builtin import BuiltinEmbedder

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


def test_the_session_sleeps_instead_of_spinning_when_idle(embedder: BuiltinEmbedder) -> None:
    embedder.embed_query("load the model")
    options = embedder._model.model.model.get_session_options()
    assert options.get_session_config_entry("session.intra_op.allow_spinning") == "0"
