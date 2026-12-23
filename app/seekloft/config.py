"""Seekloft's settings.

Sources, highest priority first:

1. Environment variables: ``SEEKLOFT_<SECTION>__<KEY>``, e.g. ``SEEKLOFT_INDEX__URL``.
2. The TOML file named by ``SEEKLOFT_CONFIG`` (default ``seekloft.toml`` in the working
   directory). String values may reference environment variables as ``${NAME}``, so
   secrets can stay in ``.env``.
3. Defaults.

Only the core sections are validated here. Each plugin section (``[index]``,
``[embedder]``, ``[extractors.*]``, ``[connectors.*]``) keeps extra keys, which are
validated against that plugin's own ``Config`` model when it is loaded.
"""

import os
import re
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from seekloft import legacy
from seekloft.auth.settings import AuthSettings
from seekloft.errors import ConfigError
from seekloft.logs import LogFormat
from seekloft.offline import OfflineSettings

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class PluginSection(BaseModel):
    """A section that selects a plugin; every other key belongs to the plugin."""

    model_config = ConfigDict(extra="allow")

    @property
    def options(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class IndexSection(PluginSection):
    backend: str = "meilisearch"


class EmbedderSection(PluginSection):
    backend: str = "builtin"


class AnswererSection(PluginSection):
    backend: str | None = Field(
        None, description="Answer model for 'Ask' (e.g. 'ollama'); unset: no Ask."
    )


class ConnectorSection(PluginSection):
    type: str | None = Field(
        default=None, description="Connector plugin to use; defaults to the section name."
    )
    enabled: bool = True
    owner: str | None = Field(
        default=None,
        description="Account that owns the source; default: the first admin. "
        "Set here, it can't be changed on the Sources page.",
    )
    visibility: Literal["private", "everyone"] | None = Field(
        default=None,
        description="Who finds the source's items: 'private' (its owner only) or "
        "'everyone' with an account. Default: private, changeable on the Sources page.",
    )


class SearchSettings(BaseModel):
    """How the search box ranks and cuts results. Tuned with bench/relevance.py for the
    built-in model; similarity values differ between models, so re-tune after a switch."""

    model_config = ConfigDict(extra="forbid")

    min_similarity: float = Field(
        0.62,
        ge=0,
        le=1,
        description="Hits found only by meaning (no word matched) need at least this "
        "similarity (0-1); 0 keeps them all.",
    )
    max_semantic: int = Field(
        3, ge=0, description="At most this many hits found only by meaning per search."
    )


class LimitSettings(BaseModel):
    """Requests per minute per caller (a signed-in user, else a client address); 0 turns
    a limit off. Short bursts up to a minute's worth pass, so typing, paging and a
    service's batch of webhooks never notice; only a steady flood gets 429."""

    model_config = ConfigDict(extra="forbid")

    search_per_minute: int = Field(600, ge=0, description="/api/v1/search per caller.")
    ask_per_minute: int = Field(30, ge=0, description="/api/v1/ask per caller.")
    webhook_per_minute: int = Field(300, ge=0, description="/api/v1/hooks/* per client address.")


class IngestSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_text_chars: int = Field(
        200_000,
        ge=0,
        description="Index at most this much text per item (about 60 pages); the rest is "
        "not searchable. 0: no limit. Huge files would otherwise stall a sync for hours.",
    )
    parallel_sources: int = Field(
        3,
        ge=1,
        description="How many sources sync at the same time, so one long sync doesn't "
        "hold up the others. Embedding still runs one batch at a time.",
    )
    full_sync_share: float = Field(
        1.0,
        gt=0,
        le=1,
        description="Share of the time a full sync (a first import, a nightly pass) may "
        "spend indexing; it pauses for the rest. 0.5 halves the CPU a large import takes "
        "and doubles how long it runs. Incremental syncs and webhooks never pause.",
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEEKLOFT_", env_nested_delimiter="__", extra="forbid"
    )

    data_dir: Path = Path("data")
    host: str = "127.0.0.1"
    port: int = 8080
    log_level: str = "INFO"
    log_format: LogFormat = "json"
    web_dir: Path = Field(Path("web/build"), description="The built web app; served at /.")
    connectors_dir: Path = Field(
        Path("connectors"),
        description="Folder with your own connectors (.py files or packages), loaded at "
        "start and on reload. They run with Seekloft's full rights.",
    )
    setup_enabled: bool = Field(
        True, description="Serve the setup page's API (connection tests, discovery)."
    )
    discovery_hosts: list[str] = Field(
        default_factory=list, description="Hosts the setup page probes for known services."
    )

    index: IndexSection = IndexSection()
    embedder: EmbedderSection = EmbedderSection()
    answerer: AnswererSection = AnswererSection()
    extractors: dict[str, dict[str, Any]] = {}
    offline: OfflineSettings = OfflineSettings()
    search: SearchSettings = SearchSettings()
    ingest: IngestSettings = IngestSettings()
    limits: LimitSettings = LimitSettings()
    auth: AuthSettings = AuthSettings()
    connectors: dict[str, ConnectorSection] = {}

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings, env_settings, _TomlSource(settings_cls))


class _TomlSource(PydanticBaseSettingsSource):
    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        raise NotImplementedError  # unused: __call__ returns the whole file at once

    def __call__(self) -> dict[str, Any]:
        path = Path(os.environ.get("SEEKLOFT_CONFIG", "seekloft.toml"))
        if not path.exists():
            if "SEEKLOFT_CONFIG" in os.environ:
                raise ConfigError(f"SEEKLOFT_CONFIG points to {path}, which does not exist.")
            old = next((p for p in map(Path, legacy.OLD_CONFIGS) if p.exists()), None)
            if old is None:
                return {}
            path = old
            legacy.note(f"Reading {path}: rename it to seekloft.toml.")
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path} is not valid TOML: {exc}") from None
        result: dict[str, Any] = _interpolate(data, where=str(path))
        return result


def _interpolate(value: Any, *, where: str) -> Any:
    if isinstance(value, str):

        def sub(m: re.Match[str]) -> str:
            name = m.group(1)
            if name not in os.environ:
                raise ConfigError(f"{where} uses ${{{name}}}, but {name} is not set.")
            return os.environ[name]

        return _VAR.sub(sub, value)
    if isinstance(value, dict):
        return {k: _interpolate(v, where=where) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate(v, where=where) for v in value]
    return value


def load_settings() -> Settings:
    legacy.adopt_env()
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError.from_validation(exc, section="seekloft") from None
