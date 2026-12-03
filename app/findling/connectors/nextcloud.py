"""Nextcloud files over WebDAV: documents, notes and text files, found by name and content.

The connector walks the user's files with ``PROPFIND Depth: 1``. Nextcloud changes
a folder's ETag whenever anything below it changes, so an incremental sync only
descends into folders whose ETag moved, and a sync with no changes costs a single
request. The cursor records every folder and file ETag seen.

Ids are Nextcloud file ids, which survive renames and moves; the deep link
``/f/<fileid>`` opens the file in Nextcloud. Photos, videos and audio are skipped
(Immich is the place for photos). Use an app password of a dedicated user that
the folders to index are shared with, read-only.
"""

import fnmatch
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx
from defusedxml import ElementTree
from pydantic import Field

from findling.health import Health
from findling.sdk import (
    Checkpoint,
    Connector,
    Delete,
    HttpClient,
    HttpConnectorConfig,
    Item,
    Original,
)

_PROPFIND = b"""<?xml version="1.0"?>
<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">
  <d:prop>
    <d:getlastmodified/><d:getetag/><d:getcontenttype/><d:getcontentlength/>
    <d:resourcetype/><oc:fileid/>
  </d:prop>
</d:propfind>"""
_NS = {"d": "DAV:", "oc": "http://owncloud.org/ns"}
_CURSOR_VERSION = 1

DEFAULT_EXTENSIONS = [
    ".pdf", ".docx", ".odt", ".rtf", ".txt", ".md", ".markdown", ".csv", ".json",
    ".yaml", ".yml", ".xml", ".html", ".xlsx", ".ods", ".pptx", ".odp", ".epub",
]  # fmt: skip


class NextcloudConfig(HttpConnectorConfig):
    user: str = Field(description="Nextcloud user whose files are indexed.")
    root: str = Field("/", description="Folder to index, relative to the user's files.")
    exclude: list[str] = Field(
        default_factory=list,
        description="Glob patterns of paths to skip, relative to root, e.g. 'Archive/*'.",
    )
    skip_types: list[str] = Field(
        default_factory=lambda: ["image/", "video/", "audio/"],
        description="Content-type prefixes that are not indexed at all.",
    )
    extensions: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EXTENSIONS),
        description="Files with these extensions are downloaded for their text; "
        "others are found by name only.",
    )
    max_file_mb: float = Field(50, gt=0, description="Larger files are found by name only.")


@dataclass(frozen=True, slots=True)
class _Entry:
    path: str  # relative to root, "" for root itself
    etag: str
    fileid: str
    modified: datetime
    is_dir: bool
    mime: str
    size: int


@dataclass
class _State:
    dirs: dict[str, str]
    files: dict[str, list[str]]  # path -> [fileid, etag]

    def dump(self) -> str:
        return json.dumps(
            {"v": _CURSOR_VERSION, "dirs": self.dirs, "files": self.files}, separators=(",", ":")
        )

    @classmethod
    def load(cls, cursor: str) -> "_State":
        data = json.loads(cursor)
        if data.get("v") != _CURSOR_VERSION:
            raise ValueError("cursor from another connector version; run a full sync")
        return cls(dirs=data["dirs"], files=data["files"])


class NextcloudConnector(Connector[NextcloudConfig]):
    name = "nextcloud"
    Config = NextcloudConfig
    default_ports = (443, 80, 11000)

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        return bool(http.get_json("/status.php").get("productname") == "Nextcloud")

    def auth(self) -> httpx.Auth | None:
        token = self.config.token
        return httpx.BasicAuth(self.config.user, token.get_secret_value()) if token else None

    def full_sync(self) -> Iterator[Item | Checkpoint]:
        state = _State({}, {})
        for change in self._walk(None, state):
            if isinstance(change, Item):
                yield change
        yield Checkpoint(state.dump())

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        previous = _State.load(cursor)
        state = _State({}, {})
        yield from self._walk(previous, state)
        yield Checkpoint(state.dump())

    has_originals = True

    def original(self, item_id: str, extra: Mapping[str, Any]) -> Original:
        path = str(extra.get("path", "")).lstrip("/")
        if not path:
            raise ValueError(f"file {item_id} has no path")
        response = self.http.get(f"{self._dav}/{quote(path)}")
        mime = response.headers.get("Content-Type", "application/octet-stream").split(";")[0]
        return Original(response.content, mime, PurePosixPath(path).name)

    def health(self) -> Health:
        try:
            self._propfind("", depth=0)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                return Health.failing("Nextcloud rejected user or app password.")
            return Health.failing(f"Nextcloud answered {exc.response.status_code} for {self._dav}")
        except httpx.HTTPError as exc:
            return Health.failing(f"Nextcloud at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    # -- walking ---------------------------------------------------------------------------

    @property
    def _dav(self) -> str:
        root = self.config.root.strip("/")
        return f"/remote.php/dav/files/{quote(self.config.user)}" + (
            f"/{quote(root)}" if root else ""
        )

    def _walk(self, previous: _State | None, state: _State) -> Iterator[Item | Delete]:
        pending = [""]
        while pending:
            folder = pending.pop()
            listing = self._propfind(folder, depth=1)
            if not listing:
                continue
            here, children = listing[0], listing[1:]
            state.dirs[folder] = here.etag
            for entry in children:
                if self._excluded(entry):
                    continue
                if entry.is_dir:
                    if previous and previous.dirs.get(entry.path) == entry.etag:
                        _copy_subtree(previous, state, entry.path)
                    else:
                        pending.append(entry.path)
                    continue
                state.files[entry.path] = [entry.fileid, entry.etag]
                if previous is None or previous.files.get(entry.path) != [entry.fileid, entry.etag]:
                    yield self._item(entry)
        if previous is not None:
            alive = {fileid for fileid, _ in state.files.values()}
            for fileid, _ in previous.files.values():
                if fileid not in alive:
                    yield Delete(fileid)

    def _propfind(self, folder: str, *, depth: int) -> list[_Entry]:
        response = self.http.request(
            "PROPFIND",
            f"{self._dav}/{quote(folder)}" if folder else f"{self._dav}/",
            headers={"Depth": str(depth), "Content-Type": "application/xml"},
            content=_PROPFIND,
        )
        return [e for e in (self._parse(r) for r in _responses(response.text)) if e is not None]

    def _parse(self, response: Any) -> _Entry | None:
        href = unquote(urlsplit(response.findtext("d:href", "", _NS)).path)
        base = unquote(urlsplit(self._dav).path)
        if not href.startswith(base):
            return None
        prop = response.find("d:propstat/d:prop", _NS)
        if prop is None:
            return None
        modified = prop.findtext("d:getlastmodified", "", _NS)
        return _Entry(
            path=href[len(base) :].strip("/"),
            etag=prop.findtext("d:getetag", "", _NS).strip('"'),
            fileid=prop.findtext("oc:fileid", "", _NS),
            modified=parsedate_to_datetime(modified).astimezone(UTC) if modified else _EPOCH,
            is_dir=prop.find("d:resourcetype/d:collection", _NS) is not None,
            mime=prop.findtext("d:getcontenttype", "", _NS),
            size=int(prop.findtext("d:getcontentlength", "0", _NS) or 0),
        )

    def _excluded(self, entry: _Entry) -> bool:
        if not entry.is_dir and entry.mime.startswith(tuple(self.config.skip_types)):
            return True
        path = entry.path + ("/" if entry.is_dir else "")
        return any(fnmatch.fnmatch(path, pattern) for pattern in self.config.exclude)

    def _item(self, entry: _Entry) -> Item:
        name = PurePosixPath(entry.path).name
        text = ""
        suffix = PurePosixPath(name).suffix.lower()
        if suffix in self.config.extensions and entry.size <= self.config.max_file_mb * 1e6:
            data = self.http.get(f"{self._dav}/{quote(entry.path)}").content
            text = self.extract(data, filename=name, mime=entry.mime or None)
        folder = str(PurePosixPath(entry.path).parent)
        return Item(
            id=entry.fileid,
            kind="file",
            title=name,
            text=text,
            url=f"{self.config.url}/f/{entry.fileid}",
            updated=entry.modified,
            tags=[],
            extra={"path": "/" + entry.path, "folder": "" if folder == "." else folder},
        )


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _responses(xml: str) -> list[Any]:
    return list(ElementTree.fromstring(xml).findall("d:response", _NS))


def _copy_subtree(previous: _State, state: _State, folder: str) -> None:
    prefix = folder + "/"
    for path, etag in previous.dirs.items():
        if path == folder or path.startswith(prefix):
            state.dirs[path] = etag
    for path, entry in previous.files.items():
        if path.startswith(prefix):
            state.files[path] = entry
