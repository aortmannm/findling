"""Split text into overlapping chunks that fit an embedding model, and hash them.

Chunks follow paragraph and sentence boundaries where possible. The same text
always gives the same chunks and hashes, so unchanged text is never re-embedded.
"""

import hashlib
import re
from dataclasses import dataclass

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_SPACES = re.compile("[ \t\f\v\u00a0]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


@dataclass(frozen=True, slots=True)
class Chunk:
    no: int
    text: str


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def normalize(text: str) -> str:
    """Collapse runs of spaces, keep paragraph breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = (_SPACES.sub(" ", p).strip() for p in _BLANK_LINES.split(text))
    return "\n\n".join(" ".join(line.strip() for line in p.split("\n")) for p in paragraphs if p)


def chunk_text(text: str, *, size: int = 1000, overlap: int = 150) -> list[Chunk]:
    """Split ``text`` into chunks of at most ``size`` characters.

    Each chunk after the first starts with up to ``overlap`` characters from the end
    of the previous one, so a sentence cut at a boundary is still found.
    """
    if not 0 <= overlap < size - 2:
        raise ValueError("overlap must be >= 0 and smaller than size")
    pieces = [
        p for para in normalize(text).split("\n\n") for p in _split_long(para, size - overlap - 2)
    ]
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + 2 + len(piece) > size:
            chunks.append(current)
            current = _tail(current, overlap)
        current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return [Chunk(no=i, text=c) for i, c in enumerate(chunks)]


def _split_long(paragraph: str, limit: int) -> list[str]:
    """Break a paragraph longer than ``limit`` at sentences, then at words."""
    if len(paragraph) <= limit:
        return [paragraph]
    out: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(paragraph):
        for word in sentence.split(" ") if len(sentence) > limit else [sentence]:
            sep = " " if current else ""
            if len(current) + len(sep) + len(word) > limit and current:
                out.append(current)
                current, sep = "", ""
            while len(word) > limit:  # a single "word" longer than a chunk, e.g. base64
                out.append(word[:limit])
                word = word[limit:]
            current = f"{current}{sep}{word}"
    if current:
        out.append(current)
    return out


def _tail(text: str, length: int) -> str:
    """The last ``length`` characters of ``text``, starting at a word boundary."""
    if length == 0 or len(text) <= length:
        return "" if length == 0 else text
    tail = text[-length:]
    space = tail.find(" ")
    return tail[space + 1 :] if space != -1 else tail
