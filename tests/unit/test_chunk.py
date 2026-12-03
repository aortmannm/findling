from findling.ingest.chunk import chunk_text, normalize, text_hash

SENTENCE = "Der Luftdruck der Federgabel liegt bei achtzig psi."  # 51 chars


def test_short_text_is_one_chunk() -> None:
    chunks = chunk_text("Packing list: tent, stove.")
    assert [c.text for c in chunks] == ["Packing list: tent, stove."]


def test_empty_text_gives_no_chunks() -> None:
    assert chunk_text("  \n\n \t ") == []


def test_chunks_respect_the_size_limit() -> None:
    text = "\n\n".join(" ".join([SENTENCE] * 5) for _ in range(20))
    chunks = chunk_text(text, size=300, overlap=60)
    assert len(chunks) > 1
    assert all(len(c.text) <= 300 for c in chunks)
    assert [c.no for c in chunks] == list(range(len(chunks)))


def test_a_cut_sentence_is_repeated_at_the_start_of_the_next_chunk() -> None:
    text = " ".join(f"Satz {i} über die Gabel." for i in range(60))
    first, second, *_ = chunk_text(text, size=200, overlap=50)
    shared = next(n for n in range(50, 0, -1) if first.text.endswith(second.text[:n]))
    assert shared >= 20, "the next chunk should start with the end of the previous one"


def test_a_word_longer_than_a_chunk_is_split() -> None:
    blob = "x" * 2500
    chunks = chunk_text(blob, size=1000, overlap=100)
    assert "".join(c.text for c in chunks).count("x") >= 2500
    assert all(len(c.text) <= 1000 for c in chunks)


def test_editing_the_end_keeps_the_earlier_chunks() -> None:
    paragraphs = [f"Absatz {i}. " + SENTENCE * 3 for i in range(10)]
    before = chunk_text("\n\n".join(paragraphs), size=400, overlap=0)
    after = chunk_text(
        "\n\n".join([*paragraphs[:-1], "Ganz neuer letzter Absatz."]), size=400, overlap=0
    )
    assert [c.text for c in before[:-1]] == [c.text for c in after[: len(before) - 1]]


def test_normalize_collapses_spaces_but_keeps_paragraphs() -> None:
    assert normalize("a  b\u00a0 c\r\nd\n\n\n e") == "a b c d\n\ne"


def test_hash_is_stable_and_content_sensitive() -> None:
    assert text_hash("Federgabel") == text_hash("Federgabel")
    assert text_hash("Federgabel") != text_hash("federgabel")
