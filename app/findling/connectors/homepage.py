"""Homepage (gethomepage.dev): your services and bookmarks as search results.

Typing "paperless" finds Paperless itself, not only documents in it. Reads the
same service and bookmark lists the Homepage dashboard shows: from Homepage's own
``/api/services`` and ``/api/bookmarks`` (which include services found through
Docker labels), or from its ``services.yaml`` and ``bookmarks.yaml`` in a mounted
config folder.

Only a whitelist of fields is read (name, description, href, siteMonitor, ping):
widget settings carry API keys and passwords and never reach the index.
"""

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit, urlunsplit

import httpx
import yaml
from pydantic import Field, SecretStr, field_validator, model_validator

from findling.errors import FindlingError
from findling.health import Health
from findling.sdk import ConnectorConfig, HttpClient, Item, SnapshotConnector

#: Homepage has no times at all: the epoch as ``updated`` and no ``date``, so search
#: shows no date for these items instead of 1970.
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_ADVANCED: dict[str, Any] = {"x-advanced": True}


class HomepageError(FindlingError):
    """Homepage can't be read; the message says what to change."""


class HomepageConfig(ConnectorConfig):
    url: str | None = Field(
        None,
        description="Address of Homepage, e.g. http://192.0.2.20:3000. Its host:port must be "
        "in Homepage's HOMEPAGE_ALLOWED_HOSTS.",
    )
    config_dir: Path | None = Field(
        None,
        title="Config folder",
        description="Instead of url: Homepage's config folder (services.yaml, bookmarks.yaml) "
        "mounted into the container. Misses services from Docker labels.",
        json_schema_extra=_ADVANCED,
    )
    username: str | None = Field(
        None, description="User name, if a proxy in front of Homepage asks for one."
    )
    password: SecretStr | None = Field(None, description="Password for that user name.")
    header_name: str | None = Field(
        None,
        description="Header a proxy in front of Homepage wants, e.g. X-Api-Key.",
        json_schema_extra=_ADVANCED,
    )
    header_value: SecretStr | None = Field(
        None, description="Value of that header.", json_schema_extra=_ADVANCED
    )
    verify_tls: bool = Field(True, description="Verify Homepage's HTTPS certificate.")
    timeout: float = Field(30.0, gt=0, description="Seconds before a request times out.")

    @field_validator("url")
    @classmethod
    def _absolute(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        if not v.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/")

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if (self.url is None) == (self.config_dir is None):
            raise ValueError("set either url or config_dir")
        if self.password is not None and not self.username:
            raise ValueError("password needs a username")
        if (self.header_name is None) != (self.header_value is None):
            raise ValueError("header_name and header_value go together")
        return self


class HomepageConnector(SnapshotConnector[HomepageConfig]):
    name = "homepage"
    Config = HomepageConfig

    def snapshot(self) -> Iterator[Item]:
        services, bookmarks = self._groups()
        for group in services:
            yield from self._services(group, ())
        for group in bookmarks:
            path = (str(group.get("name") or ""),)
            for entry in group.get("bookmarks") or []:
                if item := self._item(entry, path, kind="bookmark"):
                    yield item

    def health(self) -> Health:
        try:
            if self.config.config_dir is not None:
                _read_yaml(self.config.config_dir / "services.yaml")
            else:
                self._get("/api/services")
        except HomepageError as exc:
            return Health.failing(str(exc))
        return Health.healthy()

    # -- reading ------------------------------------------------------------------------

    @cached_property
    def http(self) -> HttpClient:
        if self.config.url is None:
            raise TypeError("Homepage reads its config folder; there is no url")
        auth = None
        if self.config.username and self.config.password:
            auth = httpx.BasicAuth(self.config.username, self.config.password.get_secret_value())
        headers = {}
        if self.config.header_name and self.config.header_value:
            headers[self.config.header_name] = self.config.header_value.get_secret_value()
        return HttpClient(
            self.config.url,
            auth=auth,
            headers=headers,
            timeout=self.config.timeout,
            verify=self.config.verify_tls,
            transport=self._transport,
            retry=self._retry,
        )

    def _groups(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Service and bookmark groups, in the shape of Homepage's API."""
        folder = self.config.config_dir
        if folder is None:
            return self._get("/api/services"), self._get("/api/bookmarks")
        services = _services_from_yaml(_read_yaml(folder / "services.yaml"))
        bookmarks_file = folder / "bookmarks.yaml"
        bookmarks = _read_yaml(bookmarks_file) if bookmarks_file.exists() else []
        return services, _bookmarks_from_yaml(bookmarks)

    def _get(self, path: str) -> Any:
        where = f"Homepage at {self.config.url}"
        try:
            response = self.http.get(path)
        except httpx.HTTPStatusError as exc:
            raise HomepageError(self._refusal(exc.response)) from exc
        except httpx.HTTPError as exc:
            raise HomepageError(f"{where} is not reachable: {exc}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise HomepageError(
                f"{where} answered {path} with something other than JSON, likely a sign-in "
                "page of a proxy in front of it. Set username/password or a header for it."
            ) from exc
        if not isinstance(body, list):
            raise HomepageError(f"{where} answered {path} with no list of groups.")
        return body

    def _refusal(self, response: httpx.Response) -> str:
        where = f"Homepage at {self.config.url}"
        status = response.status_code
        if status == 400 and "host validation" in response.text.lower():
            host = urlsplit(str(self.config.url)).netloc
            return (
                f"{where} refused the host name {host!r} (400). Add {host} to "
                "HOMEPAGE_ALLOWED_HOSTS in Homepage's environment and restart it."
            )
        if status in (401, 403):
            return (
                f"{where} refused access ({status}). If a proxy in front of it asks for a "
                "sign-in, set username and password (or header_name and header_value). "
                "Homepage's own sign-in (HOMEPAGE_AUTH_ENABLED) can't be used by Findling: "
                "read its config folder instead (config_dir)."
            )
        return f"{where} answered {status} for {response.request.url.path}."

    # -- mapping ------------------------------------------------------------------------

    def _services(self, group: Mapping[str, Any], parent: tuple[str, ...]) -> Iterator[Item]:
        path = (*parent, str(group.get("name") or ""))
        for entry in group.get("services") or []:
            if item := self._item(entry, path, kind="service"):
                yield item
        for sub in group.get("groups") or []:
            yield from self._services(sub, path)

    def _item(self, entry: Mapping[str, Any], path: tuple[str, ...], *, kind: str) -> Item | None:
        name = str(entry.get("name") or "")
        href = _without_credentials(str(entry.get("href") or ""))
        if not (name and href.startswith(("http://", "https://"))):
            return None
        groups = [g for g in path if g]
        hosts = [h for key in ("siteMonitor", "ping") if (h := _host(entry.get(key)))]
        lines = [str(entry.get("description") or ""), " / ".join(groups), href, *hosts]
        return Item(
            id=f"{kind}:{'/'.join(path)}/{name}",
            kind=kind,
            title=name,
            text="\n".join(dict.fromkeys(line for line in lines if line)),
            url=href,
            updated=_EPOCH,
            tags=groups,
        )


def _read_yaml(file: Path) -> Any:
    try:
        return yaml.safe_load(file.read_text(encoding="utf-8")) or []
    except OSError as exc:
        raise HomepageError(f"Can't read {file}: {exc.strerror}. Is the folder mounted?") from exc
    except yaml.YAMLError as exc:
        raise HomepageError(f"{file} is not valid YAML: {exc}") from exc


def _services_from_yaml(data: Any) -> list[dict[str, Any]]:
    """``services.yaml`` (``- Group: [- Name: {...} | - Subgroup: [...]]``) as API groups."""
    groups = []
    for block in _list(data):
        for name, entries in _mapping(block).items():
            services: list[dict[str, Any]] = []
            subgroups: list[dict[str, Any]] = []
            for entry in _list(entries):
                for key, value in _mapping(entry).items():
                    if isinstance(value, list):
                        subgroups += _services_from_yaml([{key: value}])
                    elif isinstance(value, dict):
                        services.append({**value, "name": key})
            groups.append({"name": name, "services": services, "groups": subgroups})
    return groups


def _bookmarks_from_yaml(data: Any) -> list[dict[str, Any]]:
    """``bookmarks.yaml`` (``- Group: [- Name: [{href: ...}]]``) as API groups."""
    groups = []
    for block in _list(data):
        for name, entries in _mapping(block).items():
            bookmarks = []
            for entry in _list(entries):
                for key, value in _mapping(entry).items():
                    fields = _mapping(value[0]) if _list(value) else {}
                    bookmarks.append({**fields, "name": key})
            groups.append({"name": name, "bookmarks": bookmarks})
    return groups


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _mapping(value: Any) -> dict[str, Any]:
    return {str(k): v for k, v in value.items()} if isinstance(value, dict) else {}


def _without_credentials(url: str) -> str:
    """``url`` without a ``user:password@`` part, which must not reach the index."""
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))


def _host(value: Any) -> str | None:
    """The host name of a siteMonitor URL or ping target, nothing else of it."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return urlsplit(text if "://" in text else f"//{text}").hostname
    except ValueError:
        return None
