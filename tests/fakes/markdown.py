"""A folder of invented Markdown notes, and a fake Git web UI that serves them."""

import tempfile
from pathlib import Path
from urllib.parse import unquote

import httpx

from findling.testing import FakeService, route


class FakeNotesFolder(FakeService):
    base_url = "http://git.example"
    link_template = "http://git.example/me/notes/src/branch/main/{path}"

    def __init__(self) -> None:
        super().__init__()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.write(
            "Runbooks/Backup.md",
            "# Backup wiederherstellen\n\nSnapshot auswählen, Restore starten.",
        )
        self.write("Fahrrad.md", "---\ntags: [bike]\ndate: 2024-05-01\n---\nFedergabel: 80 psi.")
        self.write(".git/config", "[core]")

    def write(self, rel: str, text: str) -> str:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return rel

    def remove(self, rel: str) -> None:
        (self.root / rel).unlink()

    @route("GET", r"/me/notes/src/branch/main/(?P<rel>.+)")
    def file_page(self, request: httpx.Request, rel: str) -> httpx.Response:
        return httpx.Response(200 if (self.root / unquote(rel)).is_file() else 404)
