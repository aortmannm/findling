import io
from typing import ClassVar

import docx
import httpx

from findling.ingest.extract import Extractors, guess_mime
from findling.ingest.extractors import TikaExtractor


def minimal_pdf(text: str) -> bytes:
    """A one-page PDF with a text layer, built by hand so the test needs no PDF writer."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()


def test_plain_text_in_utf8_and_windows_encoding() -> None:
    extractors = Extractors.builtin()
    assert extractors.extract("Äpfel".encode(), filename="list.txt") == "Äpfel"
    assert extractors.extract("Äpfel".encode("cp1252"), filename="list.txt") == "Äpfel"


def test_markdown_counts_as_text() -> None:
    assert guess_mime("notes.md", None) == "text/markdown"
    assert Extractors.builtin().extract(b"# Runbook", filename="notes.md") == "# Runbook"


def test_pdf_text_layer() -> None:
    text = Extractors.builtin().extract(minimal_pdf("Federgabel Service"), filename="bike.pdf")
    assert "Federgabel Service" in text


def test_docx_paragraphs_and_tables() -> None:
    document = docx.Document()
    document.add_paragraph("Rezept: Apfelkuchen")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Mehl"
    table.rows[0].cells[1].text = "250 g"
    buffer = io.BytesIO()
    document.save(buffer)
    text = Extractors.builtin().extract(buffer.getvalue(), filename="kuchen.docx")
    assert "Rezept: Apfelkuchen" in text
    assert "Mehl | 250 g" in text


def test_unknown_types_give_empty_text() -> None:
    assert Extractors.builtin().extract(b"\x00\x01", filename="photo.heic") == ""


class _Empty:
    name: ClassVar[str] = "empty"
    priority: ClassVar[int] = 10

    def handles(self, mime: str) -> bool:
        return True

    def extract(self, data: bytes, *, mime: str) -> str:
        return "   "


class _Broken(_Empty):
    name: ClassVar[str] = "broken"

    def extract(self, data: bytes, *, mime: str) -> str:
        raise ValueError("corrupt file")


class _Ocr(_Empty):
    name: ClassVar[str] = "ocr"
    priority: ClassVar[int] = 0

    def extract(self, data: bytes, *, mime: str) -> str:
        return "text from OCR"


def test_falls_through_to_the_next_extractor_when_one_finds_no_text() -> None:
    """A scanned PDF has no text layer; the lower-priority OCR extractor gets it next."""
    chain = Extractors([_Ocr(), _Empty(), _Broken()])
    assert chain.extract(b"%PDF", filename="scan.pdf") == "text from OCR"


def _fake_tika(version: int, calls: list[str]) -> httpx.Client:
    """Tika 3 serves plain text at /tika; Tika 4 sends Markdown there, plain text at /tika/text."""

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/tika/text":
            if version == 3:  # 3.x answers /tika/text with JSON only
                return httpx.Response(406)
            return httpx.Response(200, text="Invoice\nTotal 1.234")
        text = "# Invoice\n\nTotal 1\\.234" if version == 4 else "Invoice\nTotal 1.234"
        return httpx.Response(200, text=text)

    return httpx.Client(base_url="http://tika.example", transport=httpx.MockTransport(handle))


def test_tika_plain_text_from_tika_3_and_4() -> None:
    for version in (3, 4):
        calls: list[str] = []
        tika = TikaExtractor(TikaExtractor.Config(url="http://tika.example"))
        tika._client = _fake_tika(version, calls)
        assert tika.extract(b"%PDF", mime="application/pdf") == "Invoice\nTotal 1.234"
        assert tika.extract(b"%PDF", mime="application/pdf") == "Invoice\nTotal 1.234"
        # The working endpoint is remembered: Tika 3 costs one extra request, once.
        assert calls == (["/tika/text", "/tika", "/tika"] if version == 3 else ["/tika/text"] * 2)
