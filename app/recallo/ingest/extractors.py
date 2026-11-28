"""Built-in extractors: plain text, PDF, DOCX, and Apache Tika for everything else."""

import io
from typing import ClassVar

import httpx
from pydantic import BaseModel, ConfigDict

_TEXT_TYPES = (
    "application/json",
    "application/xml",
    "application/x-yaml",
    "application/yaml",
    "application/toml",
)


class _NoOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextExtractor:
    name: ClassVar[str] = "text"
    priority: ClassVar[int] = 10
    Config = _NoOptions

    def __init__(self, config: _NoOptions) -> None:
        pass

    def handles(self, mime: str) -> bool:
        return mime.startswith("text/") or mime in _TEXT_TYPES

    def extract(self, data: bytes, *, mime: str) -> str:
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("latin-1")


class PdfExtractor:
    name: ClassVar[str] = "pdf"
    priority: ClassVar[int] = 10
    Config = _NoOptions

    def __init__(self, config: _NoOptions) -> None:
        pass

    def handles(self, mime: str) -> bool:
        return mime == "application/pdf"

    def extract(self, data: bytes, *, mime: str) -> str:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)


class DocxExtractor:
    name: ClassVar[str] = "docx"
    priority: ClassVar[int] = 10
    Config = _NoOptions
    MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def __init__(self, config: _NoOptions) -> None:
        pass

    def handles(self, mime: str) -> bool:
        return mime == self.MIME

    def extract(self, data: bytes, *, mime: str) -> str:
        import docx

        doc = docx.Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(parts)


class TikaExtractor:
    """Apache Tika server (compose profile ``tika``): many formats, OCR for scans."""

    name: ClassVar[str] = "tika"
    priority: ClassVar[int] = 0

    class Config(BaseModel):
        model_config = ConfigDict(extra="forbid")
        url: str
        timeout: float = 120.0

    def __init__(self, config: Config) -> None:
        self._client = httpx.Client(base_url=config.url, timeout=config.timeout)

    def handles(self, mime: str) -> bool:
        return True

    def extract(self, data: bytes, *, mime: str) -> str:
        response = self._client.put(
            "/tika", content=data, headers={"Accept": "text/plain", "Content-Type": mime}
        )
        response.raise_for_status()
        return response.text
