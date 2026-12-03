import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from findling.connectors.homeassistant import HomeAssistantConnector
from findling.connectors.immich import ImmichConnector
from findling.connectors.paperless import PaperlessConnector
from findling.sdk import Connector
from findling.setup import (
    ScanError,
    Scanner,
    check_connection,
    describe,
    discover,
    expand_hosts,
    suggested_network,
)
from tests.fakes.homeassistant import FakeHomeAssistant
from tests.fakes.immich import FakeImmich
from tests.fakes.paperless import TOKEN, FakePaperless

TYPES: dict[str, type[Connector[Any]]] = {
    "paperless": PaperlessConnector,
    "homeassistant": HomeAssistantConnector,
    "immich": ImmichConnector,
}


def routed(by_host: dict[str, httpx.MockTransport]) -> httpx.MockTransport:
    """One transport for several fake hosts; unknown hosts refuse the connection."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}:{request.url.port}"
        if key not in by_host:
            raise httpx.ConnectError("refused", request=request)
        return by_host[key].handle_request(request)

    return httpx.MockTransport(handler)


def test_describe_lists_types_with_docs_and_schema() -> None:
    [info, *_] = describe({"paperless": PaperlessConnector})
    assert info.type == "paperless"
    assert info.summary.startswith("Paperless-ngx")
    assert "token" in info.schema["properties"]


def test_discover_finds_services_by_their_fingerprint() -> None:
    transport = routed(
        {
            "192.0.2.10:8000": FakePaperless().transport,
            "192.0.2.11:8123": FakeHomeAssistant().transport,
            "192.0.2.11:2283": FakeImmich().transport,
        }
    )
    found = discover(["192.0.2.10", "192.0.2.11", "192.0.2.12"], types=TYPES, transport=transport)
    assert sorted((f.type, f.url) for f in found) == [
        ("homeassistant", "http://192.0.2.11:8123"),
        ("immich", "http://192.0.2.11:2283"),
        ("paperless", "http://192.0.2.10:8000"),
    ]


def test_a_working_token_gives_the_config_section_with_secrets_in_env() -> None:
    fake = FakePaperless()
    result = check_connection(
        "paperless",
        "docs",
        {"url": fake.base_url, "token": TOKEN, "exclude_tags": ["privat"]},
        types=TYPES,
        transport=fake.transport,
    )
    assert result.ok
    assert result.toml == (
        "[connectors.docs]\n"
        'type = "paperless"\n'
        'url = "http://paperless.example:8000"\n'
        'token = "${DOCS_TOKEN}"  # put DOCS_TOKEN=... into .env\n'
        'exclude_tags = ["privat"]\n'
    )
    assert TOKEN not in result.toml


def test_a_wrong_token_and_invalid_settings_are_explained() -> None:
    fake = FakePaperless()
    wrong = check_connection(
        "paperless",
        "paperless",
        {"url": fake.base_url, "token": "nope"},
        types=TYPES,
        transport=fake.transport,
    )
    assert not wrong.ok
    assert "token" in wrong.detail
    invalid = check_connection("paperless", "paperless", {"token": "x"}, types=TYPES)
    assert not invalid.ok
    assert "url: Field required" in invalid.detail


def test_networks_expand_to_hosts_with_limits() -> None:
    assert expand_hosts(["192.0.2.0/30", "nas.example"]) == [
        "192.0.2.1",
        "192.0.2.2",
        "nas.example",
    ]
    assert len(expand_hosts(["10.1.0.0/22"])) == 1022  # privacy:allow - example range
    with pytest.raises(ScanError, match="too large"):
        expand_hosts(["10.0.0.0/16"])  # privacy:allow - example range
    with pytest.raises(ScanError, match="not a private network"):
        expand_hosts(["8.8.8.0/24"])
    with pytest.raises(ScanError, match="not a network"):
        expand_hosts(["192.0.2.0/33"])


def test_only_open_ports_are_probed_over_http() -> None:
    probed: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        probed.append(f"{request.url.host}:{request.url.port}")
        return FakeImmich().transport.handle_request(request)

    found = discover(
        ["192.0.2.0/30"],
        types=TYPES,
        transport=httpx.MockTransport(handler),
        port_open=lambda host, port, timeout: (host, port) == ("192.0.2.2", 2283),
    )
    assert [(f.type, f.url) for f in found] == [("immich", "http://192.0.2.2:2283")]
    assert set(probed) == {"192.0.2.2:2283"}
    assert not any("Authorization" in h or "x-api-key" in h for h in probed)


def test_the_suggested_network_is_the_admins_own_private_slash_24() -> None:
    assert suggested_network("192.0.2.77") == "192.0.2.0/24"
    assert suggested_network("8.8.8.8") is None
    assert suggested_network("127.0.0.1") is None


def endless(request: httpx.Request) -> httpx.Response:
    """A device that streams forever, like a camera on port 80."""

    def chunks() -> Iterator[bytes]:
        while True:
            yield b"x" * 4096

    return httpx.Response(200, stream=_Stream(chunks()))


class _Stream(httpx.SyncByteStream):
    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks

    def __iter__(self) -> Iterator[bytes]:
        return self._chunks


def trickle(request: httpx.Request) -> httpx.Response:
    """A device that answers one byte now and then, forever."""

    def chunks() -> Iterator[bytes]:
        while True:
            time.sleep(0.2)
            yield b"x"

    return httpx.Response(200, stream=_Stream(chunks()))


def test_a_device_that_streams_forever_cannot_hold_up_the_scan() -> None:
    scanner = Scanner(transport=httpx.MockTransport(endless), per_host=2.0, deadline=10.0)
    started = time.monotonic()
    job = scanner.wait(scanner.start(["192.0.2.0/30"], TYPES))
    assert job.status == "done"
    assert job.found == []
    assert time.monotonic() - started < 5


def test_a_trickling_device_meets_the_per_host_deadline() -> None:
    scanner = Scanner(transport=httpx.MockTransport(trickle), per_host=1.0, deadline=10.0)
    started = time.monotonic()
    job = scanner.wait(scanner.start(["192.0.2.1"], TYPES))
    assert job.status == "done"
    assert time.monotonic() - started < 4


def test_the_whole_scan_has_a_deadline_and_reports_progress() -> None:
    def slow_port(host: str, port: int, timeout: float) -> bool:
        time.sleep(0.4)  # ports are checked in parallel: 0.4 s per host, 2 at a time
        return False

    scanner = Scanner(
        port_open=slow_port, transport=httpx.MockTransport(trickle), deadline=1.0, workers=2
    )
    job = scanner.start(["192.0.2.0/28"], TYPES)
    with pytest.raises(ScanError, match="already running"):
        scanner.start(["192.0.2.1"], TYPES)
    scanner.wait(job)
    assert job.status == "timed_out"
    assert 0 < job.checked < 14
    assert scanner.start(["192.0.2.1"], TYPES).status == "running", "the lock is free again"


def test_a_scan_can_be_cancelled() -> None:
    def slow_port(host: str, port: int, timeout: float) -> bool:
        time.sleep(0.2)
        return False

    scanner = Scanner(port_open=slow_port, transport=httpx.MockTransport(trickle), workers=2)
    job = scanner.start(["192.0.2.0/28"], TYPES)
    job.cancel.set()
    assert scanner.wait(job).status == "cancelled"


def test_closed_ports_dont_eat_the_per_host_budget() -> None:
    """Each closed port waits for its timeout; checked one after another, a host with
    many known ports ran out of time before reaching the open one."""

    def port_open(host: str, port: int, timeout: float) -> bool:
        if port == 2283:
            return True
        time.sleep(0.4)  # a closed port that answers slowly
        return False

    many = {name: cls for name, cls in TYPES.items()}
    scanner = Scanner(
        transport=FakeImmich().transport, port_open=port_open, per_host=1.0, deadline=10.0
    )
    job = scanner.wait(scanner.start(["192.0.2.1"], many))
    assert [f.type for f in job.found] == ["immich"]
