"""The connector base class. Subclass it; see docs/CONNECTORS.md."""

import logging
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from functools import cached_property
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic.json_schema import SkipJsonSchema

from findling.health import Health
from findling.ingest.extract import Extractors
from findling.sdk.http import HeaderAuth, HttpClient, RetryPolicy
from findling.sdk.models import Bookmark, Checkpoint, Delete, Item, Original, Reconcile
from findling.sdk.oauth import OAuthSpec


class ConnectorConfig(BaseModel):
    """Base for a connector's settings. Add your own fields; unknown keys are errors."""

    model_config = ConfigDict(extra="forbid")

    poll_interval: int = Field(60, ge=5, description="Seconds between incremental syncs.")
    max_age_days: int | None = Field(
        None,
        ge=1,
        title="Only the last days",
        description="Index only items from the last this many days (by their date), e.g. "
        "1095 for three years of mail. Empty: everything.",
    )
    webhook_secret: SecretStr | None = Field(
        None,
        description="Enables /api/v1/hooks/<source>; callers send it as X-Findling-Secret "
        "header or ?secret= query parameter.",
    )


class HttpConnectorConfig(ConnectorConfig):
    """Settings for a service with an HTTP API. ``self.http`` is built from these."""

    url: str = Field(description="Base URL of the service, e.g. http://192.0.2.10:8000")
    token: SecretStr | None = Field(None, description="API token of a read-only account.")
    verify_tls: bool = Field(True, description="Verify the service's HTTPS certificate.")
    timeout: float = Field(30.0, gt=0, description="Seconds before a request times out.")
    max_rate: float | None = Field(None, gt=0, description="Max requests per second.")
    public_url: str | None = Field(
        None,
        description="Address people use to open the service, e.g. https://photos.example.com, "
        "if it differs from url. Links in results point there; changing it needs no re-index.",
    )
    web_app: SkipJsonSchema[bool] = Field(
        False,
        description="Deprecated and ignored: the browser chosen on the phone hands links "
        "to installed web apps itself. Still accepted so older configs load.",
    )

    @field_validator("public_url")
    @classmethod
    def _public_absolute(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        if not v.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/")

    @field_validator("url")
    @classmethod
    def _absolute(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/")


class WebhooksNotSupportedError(NotImplementedError):
    pass


class CursorExpiredError(RuntimeError):
    """Raised by ``changes()`` when the service no longer accepts the cursor (a sync
    token that expired). Findling then runs a full sync instead."""


class Connector[C: ConnectorConfig](ABC):
    """Reads one service and yields :class:`Item` objects. Never writes to the service.

    Required: ``name``, ``Config``, :meth:`full_sync` and :meth:`changes`.
    Optional: :meth:`health`, :meth:`handle_webhook`, :meth:`auth`.
    """

    name: ClassVar[str]
    #: The service's name as people write it ("Home Assistant"); default: ``name``
    #: in words. Shown for a source that kept the type's name.
    title: ClassVar[str] = ""
    Config: ClassVar[type[ConnectorConfig]] = ConnectorConfig
    #: Ports the service usually listens on; the setup page probes them.
    default_ports: ClassVar[tuple[int, ...]] = ()
    #: Seconds between routine full syncs (reconcile). ``None``: never, for services
    #: whose ``changes()`` already reports every deletion; a full sync then only runs
    #: first, or when the cursor expired.
    full_sync_every: ClassVar[float | None] = 24 * 3600.0
    #: Sign-in with OAuth 2 (authorization code + PKCE) on the setup page; the refresh
    #: token lands in the config field the spec names, never in the browser.
    oauth: ClassVar[OAuthSpec | None] = None
    #: Users who aren't admins may add a source of this type for themselves. Only
    #: for services at a fixed address (a cloud mailbox): a setting that points
    #: Findling at any host would let every user probe the server's network.
    user_addable: ClassVar[bool] = False
    #: Settings only admins may change; for other users they keep their defaults
    #: (e.g. the API or IMAP address of a ``user_addable`` connector).
    admin_only_settings: ClassVar[frozenset[str]] = frozenset()
    #: Holds private data such as mail: the app asks before it is shared with everyone.
    sensitive: ClassVar[bool] = False

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        """Whether ``http``'s base URL runs this service, checked without credentials.

        Optional; used by discovery on the setup page. Keep it to one or two cheap
        ``GET`` requests that need no login.
        """
        return False

    def __init__(
        self,
        config: C,
        *,
        extractors: Extractors | None = None,
        transport: httpx.BaseTransport | None = None,
        retry: RetryPolicy | None = None,
    ) -> None:
        self.config = config
        self.log = logging.getLogger(f"findling.connectors.{self.name}")
        self._extractors = extractors or Extractors.builtin()
        self._transport = transport
        self._retry = retry

    # -- what a connector author writes ----------------------------------------------------

    @abstractmethod
    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        """Yield every item. Yield a :class:`Checkpoint` to set the cursor for :meth:`changes`.

        Findling removes indexed items that a full sync no longer yields. Long syncs
        may yield :class:`Bookmark` s and implement :meth:`resume_full_sync`.
        """

    @abstractmethod
    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint | Reconcile]:
        """Yield what changed since ``cursor``, then a :class:`Checkpoint` with the new cursor.

        If the service can't report deletions, yield none; the nightly full sync
        catches them (or yield a :class:`Reconcile` with every current id now and then).
        Raise :class:`CursorExpiredError` if the service refuses the cursor.
        """

    def resume_full_sync(self, position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        """Continue a full sync from a :class:`Bookmark` it yielded. Optional; only for
        connectors that yield bookmarks (large first syncs, such as a mailbox)."""
        raise NotImplementedError(f"{self.name} can't resume a full sync")

    def estimated_total(self) -> int | None:
        """How many items a full sync will yield, if the service can say cheaply.
        Optional; only used to show progress."""
        return None

    def public_url_hint(self) -> str | None:
        """The service's own idea of its public address, if it publishes one. Optional;
        the setup page offers it as ``public_url``."""
        return None

    #: The Android package of the service's own app, if it has one; with :meth:`app_url`,
    #: phones open results in that app instead of the browser.
    android_package: ClassVar[str | None] = None

    def app_url(self, url: str) -> str | None:
        """The address that opens the item ``url`` (as indexed) in the service's app,
        e.g. ``myapp://open/<path>``; ``None`` if the app can't open it. Optional."""
        return None

    #: Whether items may have no deep link (``Item.url = None``). Only for a connector
    #: whose links come from a setting the owner may leave empty, such as an IMAP
    #: server's webmail address; every other connector links every item.
    links_optional: ClassVar[bool] = False

    def link(self, item_id: str, url: str | None, extra: Mapping[str, Any]) -> str | None:
        """The deep link shown for an indexed item; ``url`` is the one it was indexed with.

        Override when links come from a setting the owner can change later (IMAP's
        ``link_template``), so the change shows at once, without a re-index. Optional.
        """
        return url

    #: Whether :meth:`original` is implemented (the web app offers "keep offline").
    has_originals: ClassVar[bool] = False

    def original(self, item_id: str, extra: Mapping[str, Any]) -> Original:
        """The item's original file (read-only download). Optional; set ``has_originals``.

        ``extra`` is the item's ``extra`` as yielded, e.g. a path the download needs.
        """
        raise NotImplementedError(f"{self.name} has no originals")

    def handle_webhook(self, payload: dict[str, Any]) -> Iterator[Item | Delete]:
        """Turn a webhook call from the service into changes. Optional."""
        raise WebhooksNotSupportedError(f"{self.name} has no webhook support")

    def health(self) -> Health:
        """Check that the service is reachable and the credentials work."""
        if not isinstance(self.config, HttpConnectorConfig):
            return Health.healthy("no health check")
        try:
            self.http.get("/")
        except httpx.HTTPError as exc:
            return Health.failing(f"{self.config.url} is not reachable: {exc}")
        return Health.healthy()

    def auth(self) -> httpx.Auth | None:
        """Auth for ``self.http``. Default: ``Authorization: Bearer <token>`` if a token is set."""
        token = getattr(self.config, "token", None)
        return HeaderAuth(token.get_secret_value()) if token else None

    # -- what the SDK gives a connector ----------------------------------------------------

    @cached_property
    def http(self) -> HttpClient:
        """Read-only HTTP client for ``config.url`` with auth, retries and rate limit."""
        if not isinstance(self.config, HttpConnectorConfig):
            raise TypeError(
                f"{type(self).__name__}.Config must extend HttpConnectorConfig to use http"
            )
        return HttpClient(
            self.config.url,
            auth=self.auth(),
            timeout=self.config.timeout,
            verify=self.config.verify_tls,
            max_rate=self.config.max_rate,
            transport=self._transport,
            retry=self._retry,
        )

    def extract(self, data: bytes, *, filename: str | None = None, mime: str | None = None) -> str:
        """Plain text from a file's bytes (PDF, Office, text, ...). Empty if unsupported."""
        return self._extractors.extract(data, filename=filename, mime=mime)

    def close(self) -> None:
        if "http" in self.__dict__:
            self.http.close()
