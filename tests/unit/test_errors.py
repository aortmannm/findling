"""Every API error has one shape: {"error": {"code": ..., "message": ...}}."""

import pytest
from fastapi.testclient import TestClient

from findling import setup
from findling.api.errors import Code


def error(response: object) -> tuple[int, str]:
    body = response.json()  # type: ignore[attr-defined]
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message"}, body
    assert body["error"]["message"], "a message for people"
    return response.status_code, body["error"]["code"]  # type: ignore[attr-defined]


def test_raised_errors_carry_their_code(client: TestClient) -> None:
    assert error(client.delete("/api/v1/auth/tokens/999")) == (404, Code.NOT_FOUND)


def test_validation_errors_name_the_field(client: TestClient) -> None:
    response = client.post("/api/v1/auth/tokens", json={"name": "phone"})
    assert error(response) == (422, Code.VALIDATION_FAILED)
    assert "scopes" in response.json()["error"]["message"]


def test_framework_errors_get_a_code_from_their_status(client: TestClient) -> None:
    assert error(client.get("/api/v1/no-such-endpoint")) == (404, Code.NOT_FOUND)
    assert error(client.put("/api/v1/health")) == (405, Code.METHOD_NOT_ALLOWED)


def test_the_access_guard_answers_in_the_same_shape(anonymous: TestClient) -> None:
    assert error(anonymous.get("/api/v1/status")) == (401, Code.NOT_SET_UP)


def test_sign_in_errors_are_told_apart_by_code(client: TestClient, anonymous: TestClient) -> None:
    wrong = anonymous.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"})
    assert error(wrong) == (401, Code.WRONG_CREDENTIALS)
    token = client.post("/api/v1/auth/tokens", json={"name": "t", "scopes": ["search"]})
    bearer = {"Authorization": f"Bearer {token.json()['token']}"}
    assert error(anonymous.get("/api/v1/auth/sessions", headers=bearer)) == (
        403,
        Code.TOKEN_NOT_ALLOWED,
    )


def test_a_second_scan_is_told_apart_from_a_bad_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = client.post("/api/v1/discover/jobs", json={"hosts": ["not-a-network/99"]})
    assert error(bad) == (400, Code.INVALID_REQUEST)

    def busy(*args: object, **kwargs: object) -> None:
        raise setup.ScanBusyError("a scan is already running")

    monkeypatch.setattr(setup.SCANNER, "start", busy)
    assert error(client.post("/api/v1/discover/jobs", json={"hosts": []})) == (
        429,
        Code.SCAN_RUNNING,
    )


def test_the_openapi_schema_documents_the_error_shape(client: TestClient) -> None:
    schema = client.get("/api/v1/openapi.json").json()
    assert "ErrorOut" in schema["components"]["schemas"]
