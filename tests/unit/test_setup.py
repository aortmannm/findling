from typing import Any

import httpx

from recallo.connectors.homeassistant import HomeAssistantConnector
from recallo.connectors.immich import ImmichConnector
from recallo.connectors.paperless import PaperlessConnector
from recallo.sdk import Connector
from recallo.setup import check_connection, describe, discover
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
