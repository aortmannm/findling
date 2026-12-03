"""The setup page's backend: what can be connected, where it runs, and does a token work.

Nothing here writes configuration. The page tests settings and hands back the
``findling.toml`` section to paste, with secrets referenced from ``.env``.
"""

import inspect
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import SecretStr, ValidationError

from findling.connectors.registry import connector_types
from findling.health import Health
from findling.sdk.connector import Connector
from findling.sdk.http import HttpClient, RetryPolicy
from findling.sdk.oauth import OAuthSpec

log = logging.getLogger("findling.setup")

AnyConnector = type[Connector[Any]]


@dataclass(frozen=True, slots=True)
class ConnectorInfo:
    type: str
    summary: str
    docs: str
    schema: dict[str, Any]
    oauth: OAuthSpec | None = None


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
                oauth=cls.oauth,
            )
        )
    return out


MAX_SCAN_ADDRESSES = 1024  # a /22 at most: home networks, not the internet


class ScanError(ValueError):
    """The scan can't run as asked; the message says why."""


class ScanBusyError(ScanError):
    """Another scan is running; only one runs at a time."""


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
            raise ScanError(f"{entry} is not a private network; Findling scans only those")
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


@dataclass
class ScanJob:
    """One scan, run in the background; the setup page polls it for progress."""

    id: str
    hosts: list[str]
    started: float
    status: str = "running"  # running, done, timed_out, cancelled, failed
    checked: int = 0
    found: list[Found] = field(default_factory=list)
    error: str = ""
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)


class Scanner:
    """Runs one scan at a time with hard limits, so no device can hold it up.

    - ``deadline``: the whole scan ends after this many seconds, with what it found;
    - ``per_host``: every host gets this long, ports and recognition together;
    - ``max_bytes``: a probe reads at most this much of an answer, so a device that
      streams forever (a camera, say) can't keep it busy.
    Finished jobs are forgotten after ``keep`` seconds.
    """

    def __init__(
        self,
        *,
        deadline: float = 60.0,
        per_host: float = 3.0,
        max_bytes: int = 64 * 1024,
        keep: float = 600.0,
        transport: httpx.BaseTransport | None = None,
        port_open: Callable[[str, int, float], bool] | None = None,
        workers: int = 32,
    ) -> None:
        self.deadline = deadline
        self.per_host = per_host
        self.max_bytes = max_bytes
        self.keep = keep
        self._transport = transport
        self._port_open = port_open or (_port_open if transport is None else (lambda h, p, t: True))
        self._workers = workers
        self._jobs: dict[str, ScanJob] = {}
        self._lock = threading.Lock()

    def start(
        self,
        hosts: Iterable[str],
        types: Mapping[str, AnyConnector],
        on_done: Callable[[ScanJob], None] | None = None,
    ) -> ScanJob:
        targets = expand_hosts(hosts)
        with self._lock:
            self._forget_old()
            if any(j.status == "running" for j in self._jobs.values()):
                raise ScanBusyError("a scan is already running; wait for it to finish")
            job = ScanJob(id=secrets.token_hex(8), hosts=targets, started=time.monotonic())
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, dict(types), on_done), daemon=True).start()
        return job

    def get(self, job_id: str) -> ScanJob | None:
        with self._lock:
            self._forget_old()
            return self._jobs.get(job_id)

    def wait(self, job: ScanJob) -> ScanJob:
        while job.status == "running":
            time.sleep(0.1)
        return job

    def _forget_old(self) -> None:
        now = time.monotonic()
        for job_id, job in list(self._jobs.items()):
            if job.finished is not None and now - job.finished > self.keep:
                del self._jobs[job_id]

    def _run(
        self,
        job: ScanJob,
        types: dict[str, AnyConnector],
        on_done: Callable[[ScanJob], None] | None = None,
    ) -> None:
        pool = ThreadPoolExecutor(max_workers=self._workers)
        try:
            futures = {pool.submit(self._probe_host, host, types, job): host for host in job.hosts}
            ends = job.started + self.deadline
            pending = set(futures)
            while pending and not job.cancel.is_set():
                remaining = ends - time.monotonic()
                if remaining <= 0:
                    break
                done, pending = wait(
                    pending, timeout=min(remaining, 0.5), return_when=FIRST_COMPLETED
                )
                for future in done:
                    job.checked += 1
                    job.found.extend(future.result())
            for future in pending:
                future.cancel()
            job.status = "cancelled" if job.cancel.is_set() else "timed_out" if pending else "done"
        except Exception as exc:  # a scan must never take the server down
            log.warning("scan failed", exc_info=True)
            job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            if on_done is not None and job.status in ("done", "timed_out"):
                try:
                    on_done(job)
                except Exception:
                    log.warning("storing scan results failed", exc_info=True)
            job.finished = time.monotonic()

    def _probe_host(self, host: str, types: dict[str, AnyConnector], job: ScanJob) -> list[Found]:
        """All of a host's ports at once, then recognition on the open ones, also at once,
        so the per-host budget is spent waiting once, not once per port."""
        ends = time.monotonic() + self.per_host
        ports = sorted({p for cls in types.values() for p in cls.default_ports})
        with ThreadPoolExecutor(max_workers=len(ports) or 1) as pool:
            reachable = dict(
                zip(
                    ports,
                    pool.map(lambda p: self._port_open(host, p, min(0.5, self.per_host)), ports),
                    strict=True,
                )
            )
            candidates = [
                (name, cls, port)
                for name, cls in types.items()
                for port in cls.default_ports
                if reachable.get(port)
            ]
            if job.cancel.is_set() or time.monotonic() >= ends:
                return []
            results = pool.map(lambda c: self._recognise(host, c[0], c[1], c[2], ends), candidates)
            return [found for found in results if found is not None]

    def _recognise(
        self, host: str, name: str, cls: AnyConnector, port: int, ends: float
    ) -> Found | None:
        left = ends - time.monotonic()
        if left <= 0:
            return None
        url = f"{'https' if port == 443 else 'http'}://{host}:{port}"
        client = HttpClient(
            url,
            timeout=max(0.1, min(2.0, left)),
            retry=RetryPolicy(attempts=1),
            transport=self._transport,
            verify=False,
            max_bytes=self.max_bytes,
            deadline=max(0.1, left),
        )
        try:
            return Found(name, url) if cls.detect(client) else None
        except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError):
            return None
        finally:
            client.close()


#: The server's scanner; one scan at a time across all requests.
SCANNER = Scanner()


def discover(
    hosts: Iterable[str],
    *,
    types: Mapping[str, AnyConnector] | None = None,
    transport: httpx.BaseTransport | None = None,
    port_open: Callable[[str, int, float], bool] | None = None,
    scanner: Scanner | None = None,
) -> list[Found]:
    """Scan and wait for the result (at most the scanner's deadline)."""
    if scanner is None:
        scanner = (
            SCANNER
            if transport is None and port_open is None
            else Scanner(transport=transport, port_open=port_open)
        )
    job = scanner.wait(scanner.start(hosts, types or connector_types()))
    if job.status == "failed":
        raise ScanError(job.error)
    return job.found


@dataclass(frozen=True, slots=True)
class CheckResult:
    ok: bool
    detail: str
    toml: str = ""
    public_url: str | None = None  # the service's own public address, if it tells


def secret_fields(cls: AnyConnector) -> set[str]:
    """Settings holding secrets (``SecretStr``): never sent back to a browser."""
    properties = cls.Config.model_json_schema().get("properties", {})
    return {
        name
        for name, prop in properties.items()
        if prop.get("format") == "password"
        or any(p.get("format") == "password" for p in prop.get("anyOf", []))
    }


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
    for name, info in type(config).model_fields.items():
        value = getattr(config, name)
        if name not in given or value is None or (not info.is_required() and value == info.default):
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
