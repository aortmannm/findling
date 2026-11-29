"""The setup page's backend: what can be connected, where it runs, and does a token work.

Nothing here writes configuration. The page tests settings and hands back the
``recallo.toml`` section to paste, with secrets referenced from ``.env``.
"""

import inspect
import ipaddress
import json
import logging
import re
import socket
import threading
from collections.abc import Callable, Iterable, Mapping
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


MAX_SCAN_ADDRESSES = 1024  # a /22 at most: home networks, not the internet
_SCAN_LOCK = threading.Lock()


class ScanError(ValueError):
    """The scan can't run as asked; the message says why."""


def expand_hosts(entries: Iterable[str]) -> list[str]:
    """Hosts and networks (``192.0.2.0/24``) to a list of hosts, refusing large ranges.

    Only private, loopback and link-local networks may be given as ranges, so the
    scan can't be pointed at other people's networks.
    """
    hosts: list[str] = []
    for entry in (e.strip() for e in entries):
        if not entry:
            continue
        if "/" not in entry:
            hosts.append(entry)
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ScanError(f"{entry!r} is not a network like 192.0.2.0/24") from None
        if not (network.is_private or network.is_loopback or network.is_link_local):
            raise ScanError(f"{entry} is not a private network; Recallo scans only those")
        if network.num_addresses > MAX_SCAN_ADDRESSES:
            raise ScanError(f"{entry} is too large; scan at most {MAX_SCAN_ADDRESSES} addresses")
        hosts.extend(str(h) for h in (network.hosts() if network.num_addresses > 2 else network))
        if len(hosts) > MAX_SCAN_ADDRESSES:
            raise ScanError(f"scan at most {MAX_SCAN_ADDRESSES} addresses at once")
    return list(dict.fromkeys(hosts))


def suggested_network(address: str) -> str | None:
    """The /24 around a private address, e.g. the admin's own device; None otherwise."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    if ip.version != 4 or not ip.is_private or ip.is_loopback:
        return None
    return str(ipaddress.ip_network(f"{ip}/24", strict=False))


def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def discover(
    hosts: Iterable[str],
    *,
    types: Mapping[str, AnyConnector] | None = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 2.0,
    port_open: Callable[[str, int, float], bool] | None = None,
) -> list[Found]:
    """Look for known services on hosts and private networks. Read-only and anonymous:
    a quick TCP check per port first, then each connector's ``detect()`` without
    credentials on the open ones. One scan runs at a time.
    """
    known = types or connector_types()
    targets = expand_hosts(hosts)
    ports = sorted({p for cls in known.values() for p in cls.default_ports})
    check = port_open or (_port_open if transport is None else (lambda h, p, t: True))
    if not _SCAN_LOCK.acquire(blocking=False):
        raise ScanError("a scan is already running; wait for it to finish")
    try:
        with ThreadPoolExecutor(max_workers=64) as pool:
            pairs = [(h, p) for h in targets for p in ports]
            reachable = pool.map(lambda hp: check(hp[0], hp[1], 0.5), pairs)
            open_pairs = {pair for pair, ok in zip(pairs, reachable, strict=True) if ok}
        candidates = [
            (name, cls, f"{'https' if port == 443 else 'http'}://{host}:{port}")
            for host in targets
            for name, cls in known.items()
            for port in cls.default_ports
            if (host, port) in open_pairs
        ]

        def probe(candidate: tuple[str, AnyConnector, str]) -> Found | None:
            name, cls, url = candidate
            client = HttpClient(
                url,
                timeout=timeout,
                retry=RetryPolicy(attempts=1),
                transport=transport,
                verify=False,
            )
            try:
                return Found(name, url) if cls.detect(client) else None
            except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError):
                return None
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=16) as pool:
            return [found for found in pool.map(probe, candidates) if found]
    finally:
        _SCAN_LOCK.release()


@dataclass(frozen=True, slots=True)
class CheckResult:
    ok: bool
    detail: str
    toml: str = ""
    public_url: str | None = None  # the service's own public address, if it tells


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
    hint: str | None = None
    try:
        health = connector.health()
        if health.ok:
            hint = connector.public_url_hint()
    except Exception as exc:  # a health check must never take the setup page down
        log.warning("health check crashed", exc_info=True)
        health = Health.failing(f"{type(exc).__name__}: {exc}")
    finally:
        connector.close()
    toml = _toml(type_name, source, config, given=set(options))
    return CheckResult(health.ok, health.detail or "Connected.", toml, hint)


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
