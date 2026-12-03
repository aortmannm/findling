"""In-memory fake of Nextcloud's WebDAV file API (PROPFIND and GET). Invented data.

Folder ETags change whenever anything below them changes, as in Nextcloud, so a
connector can skip unchanged folders.
"""

import base64
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from urllib.parse import quote, unquote

import httpx

from findling.testing import FakeService, route

USER = "findling"
APP_PASSWORD = "nextcloud-app-password"
DAV = f"/remote.php/dav/files/{USER}"
T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


@dataclass
class File:
    fileid: int
    content: bytes
    mime: str
    modified: datetime

    @property
    def etag(self) -> str:
        return hashlib.md5(self.content + self.modified.isoformat().encode()).hexdigest()  # noqa: S324


class FakeNextcloud(FakeService):
    base_url = "http://nextcloud.example"

    def __init__(self) -> None:
        super().__init__()
        self.clock = T0
        self.next_id = 100
        self.files: dict[str, File] = {}  # path relative to the user's root, no leading /
        self.propfinds: list[str] = []
        self.put("Documents/Federgabel Einstellungen.md", b"Luftdruck 80 psi, Rebound 6 Klicks.")
        self.put("Documents/Reisen/Packliste.txt", "Zelt, Kocher, Äpfel".encode())
        self.put("Photos/urlaub.jpg", b"\xff\xd8\xff", mime="image/jpeg")
        self.put("Archiv/backup.zip", b"PK\x03\x04", mime="application/zip")

    # -- what a user would do in Nextcloud --

    def put(self, path: str, content: bytes, mime: str | None = None) -> int:
        self.clock += timedelta(minutes=1)
        if path in self.files:
            existing = self.files[path]
            existing.content, existing.modified = content, self.clock
            return existing.fileid
        self.next_id += 1
        guessed = "text/markdown" if path.endswith(".md") else "text/plain"
        self.files[path] = File(self.next_id, content, mime or guessed, self.clock)
        return self.next_id

    def move(self, old: str, new: str) -> None:
        self.files[new] = self.files.pop(old)

    def remove(self, path: str) -> None:
        del self.files[path]

    def path_of(self, fileid: int) -> str:
        return next(p for p, f in self.files.items() if f.fileid == fileid)

    # -- the API --

    def _authorized(self, request: httpx.Request) -> bool:
        expected = base64.b64encode(f"{USER}:{APP_PASSWORD}".encode()).decode()
        return bool(request.headers.get("Authorization") == f"Basic {expected}")

    @route("PROPFIND", DAV + r"(?P<path>/.*)?")
    def propfind(self, request: httpx.Request, path: str | None) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        folder = unquote(path or "/").strip("/")
        self.propfinds.append(folder)
        if folder in self.files:
            return httpx.Response(207, text=_multistatus([self._file_entry(folder)]))
        if folder and not any(p.startswith(folder + "/") for p in self.files):
            return httpx.Response(404)
        entries = [self._dir_entry(folder)]
        if request.headers.get("Depth") == "1":
            prefix = folder + "/" if folder else ""
            children: set[str] = set()
            for p in self.files:
                if p.startswith(prefix):
                    children.add(prefix + p[len(prefix) :].split("/")[0])
            for child in sorted(children):
                entry = self._file_entry(child) if child in self.files else self._dir_entry(child)
                entries.append(entry)
        return httpx.Response(207, text=_multistatus(entries))

    @route("GET", DAV + r"/(?P<path>.+)")
    def download(self, request: httpx.Request, path: str) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        file = self.files.get(unquote(path))
        return httpx.Response(200, content=file.content) if file else httpx.Response(404)

    @route("GET", r"/f/(?P<fileid>\d+)")
    def file_page(self, request: httpx.Request, fileid: str) -> httpx.Response:
        found = any(f.fileid == int(fileid) for f in self.files.values())
        return (
            httpx.Response(200, html="<div id='content'></div>") if found else httpx.Response(404)
        )

    @route("GET", r"/status.php")
    def status(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"installed": True, "productname": "Nextcloud"})

    def _dir_entry(self, folder: str) -> str:
        prefix = folder + "/" if folder else ""
        below = sorted((p, f.etag) for p, f in self.files.items() if p.startswith(prefix))
        etag = hashlib.md5(repr(below).encode()).hexdigest()  # noqa: S324
        fileid = int(hashlib.md5(folder.encode()).hexdigest()[:6], 16)  # noqa: S324
        modified = max(
            (f.modified for p, f in self.files.items() if p.startswith(prefix)), default=T0
        )
        return _entry(folder, etag, fileid, modified, collection=True)

    def _file_entry(self, path: str) -> str:
        f = self.files[path]
        return _entry(path, f.etag, f.fileid, f.modified, mime=f.mime, size=len(f.content))


def _entry(
    path: str,
    etag: str,
    fileid: int,
    modified: datetime,
    *,
    collection: bool = False,
    mime: str = "",
    size: int = 0,
) -> str:
    href = quote(f"{DAV}/{path}" + ("/" if collection and path else ""))
    if collection and not path:
        href = f"{DAV}/"
    kind = "<d:resourcetype><d:collection/></d:resourcetype>" if collection else "<d:resourcetype/>"
    file_props = (
        ""
        if collection
        else f"<d:getcontenttype>{mime}</d:getcontenttype>"
        f"<d:getcontentlength>{size}</d:getcontentlength>"
    )
    return (
        f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>"
        f"<d:getlastmodified>{format_datetime(modified, usegmt=True)}</d:getlastmodified>"
        f'<d:getetag>"{etag}"</d:getetag>{kind}{file_props}<oc:fileid>{fileid}</oc:fileid>'
        "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
    )


def _multistatus(entries: list[str]) -> str:
    return (
        '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
        + "".join(entries)
        + "</d:multistatus>"
    )
