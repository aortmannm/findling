"""The setup page's backend: what can be connected, where it runs, and does a token work.

Nothing here writes configuration. The page tests settings and hands back the
``recallo.toml`` section to paste, with secrets referenced from ``.env``.
"""

import inspect
import json
import logging
import re
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr, ValidationError

from recallo.connectors.registry import connector_types
from recallo.health import Health
from recallo.sdk.connector import Connector
from recallo.sdk.http import HttpClient, RetryPolicy

log = logging.getLogger("recallo.setup")

AnyConnector = type[Connector[Any]]


@dataclass(frozen=True, slots=True)
class ConnectorInfo:
    type: str
    summary: str
    docs: str
    schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Found:
    type: str
    url: str


def describe(types: Mapping[str, AnyConnector] | None = None) -> list[ConnectorInfo]:
    """Every installed connector type with its docs and the JSON schema of its settings."""
    out = []
    for name, cls in sorted((types or connector_types()).items()):
        docs = inspect.getdoc(inspect.getmodule(cls)) or inspect.getdoc(cls) or ""
        out.append(
            ConnectorInfo(
                type=name,
                summary=docs.split("\n", 1)[0],
                docs=docs,
                schema=cls.Config.model_json_schema(),
            )
        )
    return out


def discover(
    hosts: Iterable[str],
    *,
    types: Mapping[str, AnyConnector] | None = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 2.0,
) -> list[Found]:
    """Probe each host on each connector's default ports; no credentials are sent."""
    candidates = [
        (name, cls, f"{scheme}://{host}:{port}")
        for host in hosts
        for name, cls in (types or connector_types()).items()
        for port in cls.default_ports
        for scheme in (("https",) if port == 443 else ("http",))
    ]

    def probe(candidate: tuple[str, AnyConnector, str]) -> Found | None:
        name, cls, url = candidate
        client = HttpClient(
            url, timeout=timeout, retry=RetryPolicy(attempts=1), transport=transport, verify=False
        )
        try:
            return Found(name, url) if cls.detect(client) else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=16) as pool:
        return [found for found in pool.map(probe, candidates) if found]


@dataclass(frozen=True, slots=True)
class CheckResult:
    ok: bool
    detail: str
    toml: str = ""


def check_connection(
    type_name: str,
    source: str,
    options: Mapping[str, Any],
    *,
    types: Mapping[str, AnyConnector] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> CheckResult:
    """Validate ``options``, run the connector's health check, and render its TOML section."""
    known = types or connector_types()
    cls = known.get(type_name)
    if cls is None:
        return CheckResult(False, f"Unknown connector type {type_name!r}.")
    settings = dict(options)
    if "timeout" in cls.Config.model_fields:
        settings.setdefault("timeout", 5.0)  # someone is waiting for the answer
    try:
        config = cls.Config.model_validate(settings)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        return CheckResult(False, f"Invalid settings: {problems}")
    connector = cls(config, transport=transport, retry=RetryPolicy(attempts=1))
    try:
        health = connector.health()
    except Exception as exc:  # a health check must never take the setup page down
        log.warning("health check crashed", exc_info=True)
        health = Health.failing(f"{type(exc).__name__}: {exc}")
    finally:
        connector.close()
    toml = _toml(type_name, source, config, given=set(options))
    return CheckResult(health.ok, health.detail or "Connected.", toml)


def _toml(type_name: str, source: str, config: Any, *, given: set[str]) -> str:
    """The ``[connectors.<source>]`` section for the settings the user entered."""
    lines = [f"[connectors.{source}]"]
    if source != type_name:
        lines.append(f'type = "{type_name}"')
    for name, field in type(config).model_fields.items():
        value = getattr(config, name)
        if (
            name not in given
            or value is None
            or (not field.is_required() and value == field.default)
        ):
            continue
        if isinstance(value, SecretStr):
            env = re.sub(r"[^A-Z0-9]+", "_", f"{source}_{name}".upper())
            lines.append(f'{name} = "${{{env}}}"  # put {env}=... into .env')
        else:
            lines.append(f"{name} = {_toml_value(value)}")
    return "\n".join(lines) + "\n"


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)
