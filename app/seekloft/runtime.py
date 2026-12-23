"""Builds the running system from settings: index, embedder, extractors, connectors."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from seekloft import plugins
from seekloft.answer.base import Answerer
from seekloft.auth.access import Pinned, SourceAccessPolicy
from seekloft.auth.service import Auth, Principal
from seekloft.auth.settings import AuthSettings
from seekloft.auth.store import AuthStore, SourceAccess
from seekloft.config import ConnectorSection, Settings
from seekloft.connectors.registry import Registry, discover
from seekloft.crypto import SecretBox
from seekloft.embed.base import Embedder
from seekloft.embed.builtin import BuiltinEmbedder
from seekloft.errors import ConfigError
from seekloft.index.base import Index
from seekloft.ingest.extract import Extractors
from seekloft.ingest.pipeline import Pipeline
from seekloft.oauth import OAuthFlows
from seekloft.offline import OfflineStore
from seekloft.sdk.connector import Connector
from seekloft.setup import secret_fields
from seekloft.sources import SavedSources
from seekloft.state import StateStore
from seekloft.sync import SyncEngine, SyncReport

log = logging.getLogger("seekloft.runtime")


@dataclass
class Runtime:
    settings: Settings
    state: StateStore
    index: Index
    embedder: Embedder
    extractors: Extractors
    connectors: dict[str, Connector[Any]]
    engine: SyncEngine
    offline: OfflineStore | None = None
    answerer: Answerer | None = None
    auth: Auth = field(default_factory=lambda: Auth(AuthStore(":memory:"), AuthSettings()))
    last_reports: dict[str, SyncReport] = field(default_factory=dict)
    registry: Registry = field(default_factory=Registry)
    saved: SavedSources = field(
        default_factory=lambda: SavedSources(Path("/nonexistent/sources.json"))
    )
    #: Sources that could not be set up (connector failed to load, bad settings).
    source_errors: dict[str, str] = field(default_factory=dict)
    #: Sign-ins in progress on the setup page.
    oauth: OAuthFlows = field(default_factory=OAuthFlows)

    def public_link(self, source: str, url: str | None) -> str | None:
        """``url`` as people open it: the source's ``public_url`` instead of its API address.

        Applied when results leave the API, so a new public address needs no re-index.
        """
        if url is None:
            return None
        connector = self.connectors.get(source)
        config = connector.config if connector else None
        internal = getattr(config, "url", None)
        public = getattr(config, "public_url", None)
        if internal and public and url.startswith(internal):
            return str(public) + url[len(str(internal)) :]
        return url

    def item_link(
        self, source: str, item_id: str, url: str | None, extra: Mapping[str, Any]
    ) -> str | None:
        """The link people open for an indexed item: the connector's current link for it
        (:meth:`Connector.link`), then :meth:`public_link`."""
        connector = self.connectors.get(source)
        if connector is not None:
            url = connector.link(item_id, url, extra)
        return self.public_link(source, url)

    def app_link(self, source: str, url: str | None) -> tuple[str, str] | None:
        """``(app address, Android package)`` that opens the item in its service's app."""
        connector = self.connectors.get(source)
        if connector is None or url is None:
            return None
        if connector.android_package is not None:
            app_url = connector.app_url(url)
            if app_url is not None:
                return app_url, connector.android_package
        return None

    def pinned_access(self) -> dict[str, Pinned]:
        """Every known source, with the owner and visibility seekloft.toml sets for it."""
        sections = self.settings.connectors
        names = {*sections, *self.connectors, *self.source_errors}
        return {
            name: Pinned(s.owner, s.visibility) if (s := sections.get(name)) else Pinned()
            for name in names
        }

    def access_records(self) -> dict[str, SourceAccess]:
        return SourceAccessPolicy(self.auth.store).records(self.pinned_access())

    def visible_sources(self, principal: Principal) -> frozenset[str]:
        """The sources whose items ``principal`` may find (see seekloft.auth.access)."""
        return SourceAccessPolicy(self.auth.store).visible(principal, self.pinned_access())

    def enabled(self, source: str) -> bool:
        return source not in self.state.disabled_sources()

    def reload_connectors(self) -> None:
        """Load connectors again (picks up changed local files) and rebuild every source."""
        for connector in self.connectors.values():
            connector.close()
        self.registry = discover(self.settings.connectors_dir)
        self.connectors, self.source_errors = _sources(
            self.settings, self.registry, self.extractors, self.saved.load()
        )

    def close(self) -> None:
        for connector in self.connectors.values():
            connector.close()
        self.index.close()
        self.state.close()
        self.auth.store.close()


def _with_data_dir(plugin: Any, options: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Plugins with a ``cache_dir`` option keep their files under ``data_dir`` by default."""
    if "cache_dir" in plugin.Config.model_fields and "cache_dir" not in options:
        return {**options, "cache_dir": settings.data_dir / "models"}
    return options


def build_runtime(settings: Settings) -> Runtime:
    state = StateStore(settings.data_dir / "state.sqlite")
    index_cls = plugins.load("seekloft.index", settings.index.backend)
    index: Index = plugins.instantiate(index_cls, settings.index.options, section="index")
    embedder_cls = plugins.load("seekloft.embedders", settings.embedder.backend)
    embedder: Embedder = plugins.instantiate(
        embedder_cls,
        _with_data_dir(embedder_cls, settings.embedder.options, settings),
        section="embedder",
    )
    extractors = Extractors.from_config(settings.extractors)

    registry = discover(settings.connectors_dir)
    saved = SavedSources(
        settings.data_dir / "sources.json", SecretBox.for_data_dir(settings.data_dir)
    )
    saved.encrypt_plain_secrets(lambda type_name: secret_fields(registry.get(type_name)))
    connectors, source_errors = _sources(settings, registry, extractors, saved.load())

    answerer: Answerer | None = None
    if settings.answerer.backend:
        answerer_cls = plugins.load("seekloft.answerers", settings.answerer.backend)
        answerer = plugins.instantiate(answerer_cls, settings.answerer.options, section="answerer")
    offline = _offline(settings, state, embedder)
    pipeline = Pipeline(
        index, embedder, state, offline=offline, max_text_chars=settings.ingest.max_text_chars
    )
    return Runtime(
        settings=settings,
        state=state,
        index=index,
        embedder=embedder,
        extractors=extractors,
        connectors=connectors,
        engine=SyncEngine(pipeline, state, full_sync_share=settings.ingest.full_sync_share),
        offline=offline,
        answerer=answerer,
        saved=saved,
        registry=registry,
        source_errors=source_errors,
        auth=Auth(AuthStore(settings.data_dir / "auth.sqlite"), settings.auth),
    )


def _sources(
    settings: Settings,
    registry: Registry,
    extractors: Extractors,
    saved: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Connector[Any]], dict[str, str]]:
    """Every configured source that could be set up, and why the others could not.

    A source whose connector failed to load or whose settings are invalid is
    reported, not fatal: the other sources keep running.
    """
    connectors: dict[str, Connector[Any]] = {}
    errors: dict[str, str] = {}
    sections = dict(settings.connectors)
    for source, entry in (saved or {}).items():
        if source in sections:
            errors[source] = "a source of this name is also in seekloft.toml, which wins"
            continue
        sections[source] = ConnectorSection(type=entry.get("type"), **entry.get("settings", {}))
    for source, section in sections.items():
        if not section.enabled:
            continue
        try:
            cls = registry.get(section.type or source)
            config = plugins.validate_config(
                cls.Config, section.options, section=f"connectors.{source}"
            )
            connectors[source] = cls(config, extractors=extractors)
        except ConfigError as exc:
            errors[source] = str(exc)
            log.error("source not started", extra={"source": source, "error": str(exc)})
        except Exception as exc:  # a connector's own __init__ may fail too
            errors[source] = f"{type(exc).__name__}: {exc}"
            log.exception("source not started", extra={"source": source})
    return connectors, errors


def _offline(settings: Settings, state: StateStore, embedder: Embedder) -> OfflineStore | None:
    """The phone copy, with the small browser model (reusing the main one if it is that)."""
    options = settings.offline
    if not options.enabled:
        return None
    small: Embedder
    on_idle: Callable[[], None] | None = None
    if isinstance(embedder, BuiltinEmbedder) and embedder.config.model == options.model:
        small = embedder
    else:
        # A second model on the same CPUs: keep it to one thread so it never crowds
        # out the main model or search.
        small = BuiltinEmbedder(
            BuiltinEmbedder.Config(
                model=options.model, cache_dir=settings.data_dir / "models", threads=1
            )
        )
        # Most of the time every item has its vector: don't keep the model loaded.
        on_idle = small.release
    return OfflineStore(
        state,
        small,
        max_text_chars=options.max_text_chars,
        max_age_days=options.max_age_days,
        on_idle=on_idle,
    )
