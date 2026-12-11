"""Gmail through the Gmail API: every mail with its attachments, signed in with Google.

Uses your own Google Cloud OAuth client and only the ``gmail.readonly`` scope, so
Findling can read mail but never change, send or delete it. Sign in with the button
on the setup page; Findling keeps the refresh token on the server, encrypted.

The first sync reads the whole mailbox, newest mail first, and survives restarts
(it continues where it stopped). After that, Gmail's history feed reports new
mail, label changes and deletions within minutes. Spam and Trash are skipped.
Results open the conversation in Gmail. Setup guide: docs/connectors/gmail.md.
"""

import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import cached_property
from typing import Any

import httpx
from pydantic import Field, SecretStr

from findling.health import Health
from findling.mail.gmail import (
    GMAIL_APP,
    GmailSettings,
    Label,
    excluded,
    gmail_app_url,
    label,
    mail_item,
)
from findling.mail.message import parse
from findling.sdk import (
    Bookmark,
    Checkpoint,
    Connector,
    CursorExpiredError,
    Delete,
    HttpClient,
    Item,
    OAuthSpec,
    RefreshTokenAuth,
    SignInRequiredError,
)

GOOGLE = OAuthSpec(
    provider="Google",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",  # noqa: S106 - an address
    scopes=("https://www.googleapis.com/auth/gmail.readonly",),
    # offline: a refresh token; consent: a new one even if access was granted before
    extra_params={"access_type": "offline", "prompt": "consent"},
    token_url_field="token_url",  # noqa: S106 - a field name
)

_ME = "/gmail/v1/users/me"
#: Resume an interrupted first sync this far before the last bookmark, so mail whose
#: position in Gmail's list differs a little from its date is not skipped.
_OVERLAP_SECONDS = 3600


class GmailConfig(GmailSettings):
    client_id: str = Field(
        title="OAuth client ID",
        description="From your Google Cloud project: APIs & Services → Credentials.",
    )
    client_secret: SecretStr = Field(title="OAuth client secret")
    refresh_token: SecretStr | None = Field(
        None,
        description="Set by 'Sign in with Google' on the setup page; never shown again.",
    )
    api_url: str = Field(
        "https://gmail.googleapis.com",
        description="Gmail API address (change only for tests).",
        json_schema_extra={"x-advanced": True},
    )
    token_url: str = Field(
        GOOGLE.token_url,
        description="Google's token endpoint (change only for tests).",
        json_schema_extra={"x-advanced": True},
    )
    max_rate: float = Field(
        20.0,
        gt=0,
        description="Requests per second at most; Gmail allows about 50 per user.",
        json_schema_extra={"x-advanced": True},
    )
    timeout: float = Field(60.0, gt=0, json_schema_extra={"x-advanced": True})


class GmailConnector(Connector[GmailConfig]):
    name = "gmail"
    title = "Gmail"
    Config = GmailConfig
    oauth = GOOGLE
    user_addable = True
    admin_only_settings = frozenset({"api_url", "token_url"})
    sensitive = True
    full_sync_every = None  # the history feed reports deletions; no daily full pass
    android_package = GMAIL_APP
    #: Bookmark the first sync this often (messages).
    bookmark_every = 200

    @cached_property
    def api(self) -> HttpClient:
        """Read-only client for the Gmail API with a fresh access token per hour."""
        auth = RefreshTokenAuth(
            self.config.token_url,
            client_id=self.config.client_id,
            client_secret=self.config.client_secret.get_secret_value(),
            refresh_token=self.config.refresh_token.get_secret_value()
            if self.config.refresh_token
            else None,
            transport=self._transport,
            timeout=self.config.timeout,
        )
        return HttpClient(
            self.config.api_url,
            auth=auth,
            timeout=self.config.timeout,
            max_rate=self.config.max_rate,
            transport=self._transport,
            retry=self._retry,
        )

    # -- contract ----------------------------------------------------------------------------

    def app_url(self, url: str) -> str | None:
        return gmail_app_url(url)

    def health(self) -> Health:
        if self.config.refresh_token is None:
            return Health.healthy("Client saved. Now sign in with Google.")
        try:
            profile = self.api.get_json(f"{_ME}/profile")
        except SignInRequiredError as exc:
            return Health.failing(f"Sign in with Google again: {exc}")
        except httpx.HTTPStatusError as exc:
            return Health.failing(_explain(exc))
        except httpx.HTTPError as exc:
            return Health.failing(f"Gmail is not reachable: {exc}")
        return Health.healthy(
            f"Signed in as {profile.get('emailAddress', '?')}, "
            f"{profile.get('messagesTotal', 0)} messages."
        )

    def estimated_total(self) -> int | None:
        if self.config.max_age_days:  # Gmail's estimate for the query; good enough for an ETA
            params = {"q": self._since(), "maxResults": 1}
            found = self.api.get_json(f"{_ME}/messages", params=params).get("resultSizeEstimate")
            return int(found) if found is not None else None
        total = self.api.get_json(f"{_ME}/profile").get("messagesTotal")
        return int(total) if total is not None else None

    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        history = str(self.api.get_json(f"{_ME}/profile")["historyId"])
        return self._backfill(history, before=None)

    def resume_full_sync(self, position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        saved = json.loads(position)
        return self._backfill(str(saved["history"]), before=int(saved["before"]))

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        start = str(json.loads(cursor)["history"])
        touched: dict[str, bool] = {}  # message id -> deleted
        latest = start
        try:
            for page in self._history_pages(start):
                latest = str(page.get("historyId", latest))
                for record in page.get("history") or []:
                    for entry in record.get("messagesDeleted") or []:
                        touched[entry["message"]["id"]] = True
                    for entry in record.get("messagesAdded") or []:
                        touched.setdefault(entry["message"]["id"], False)
                    for key in ("labelsAdded", "labelsRemoved"):
                        for entry in record.get(key) or []:
                            if set(entry.get("labelIds") or []) - {"UNREAD"}:
                                touched.setdefault(entry["message"]["id"], False)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise CursorExpiredError("Gmail's history id expired") from exc
            raise
        names = self._label_names()
        for message_id, deleted in touched.items():
            if deleted:
                yield Delete(message_id)
                continue
            item, _ = self._message(message_id, names)
            yield item if item is not None else Delete(message_id)
        yield Checkpoint(json.dumps({"history": latest}))

    # -- reading -----------------------------------------------------------------------------

    def _backfill(self, history: str, before: int | None) -> Iterator[Item | Checkpoint | Bookmark]:
        """Every message, newest first, with a bookmark every ``bookmark_every``."""
        names = self._label_names()
        params: dict[str, Any] = {"maxResults": 500}
        query = [f"before:{before}" if before is not None else "", self._since()]
        if any(query):
            params["q"] = " ".join(q for q in query if q)
        oldest: int | None = None  # seconds; the list runs from new to old
        for count, ref in enumerate(
            self.api.paginate_token(f"{_ME}/messages", params=params, results="messages"), 1
        ):
            item, received = self._message(ref["id"], names)
            if received is not None:
                oldest = received if oldest is None else min(oldest, received)
            if item is not None:
                yield item
            if count % self.bookmark_every == 0 and oldest is not None:
                position = {"history": history, "before": oldest + _OVERLAP_SECONDS}
                yield Bookmark(json.dumps(position))
        yield Checkpoint(json.dumps({"history": history}))

    def _since(self) -> str:
        """Gmail's search for the mail ``max_age_days`` keeps; "" for all of it."""
        if not self.config.max_age_days:
            return ""
        oldest = datetime.now(UTC) - timedelta(days=self.config.max_age_days)
        return f"after:{int(oldest.timestamp())}"

    def _history_pages(self, start: str) -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"startHistoryId": start, "maxResults": 500}
        while True:
            page: dict[str, Any] = self.api.get_json(f"{_ME}/history", params=params)
            yield page
            if not page.get("nextPageToken"):
                return
            params["pageToken"] = page["nextPageToken"]

    def _label_names(self) -> dict[str, str]:
        """User label ids (``Label_12``) to their names; system labels keep their ids."""
        labels = self.api.get_json(f"{_ME}/labels").get("labels") or []
        return {lab["id"]: lab["name"] for lab in labels if lab.get("type") == "user"}

    def _message(self, message_id: str, names: dict[str, str]) -> tuple[Item | None, int | None]:
        """The item (None if excluded or gone) and when Gmail received it (seconds).

        A small first request tells labels and size, so excluded mail is never
        downloaded and a message above ``max_message_bytes`` is read by its headers.
        """
        path = f"{_ME}/messages/{message_id}"
        try:
            meta = self.api.get_json(path, params={"format": "minimal"})
            received_ms = int(meta.get("internalDate") or 0)
            received = received_ms // 1000 or None
            labels = [
                Label(names[i], names[i]) if i in names else label(i)
                for i in meta.get("labelIds", [])
            ]
            if excluded(labels, self.config.exclude_labels):
                return None, received
            size = int(meta.get("sizeEstimate") or 0)
            too_large = size if size > self.config.max_message_bytes else None
            if too_large is None:
                data = self.api.get_json(path, params={"format": "raw"})
                raw = base64.urlsafe_b64decode(data["raw"] + "=" * (-len(data["raw"]) % 4))
            else:
                self.log.warning(
                    "message too large, indexing its headers only", extra={"bytes": size}
                )
                data = self.api.get_json(path, params={"format": "metadata"})
                raw = _header_bytes(data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None, None
            raise
        mail = parse(
            raw,
            max_attachment_bytes=self.config.max_attachment_bytes,
            strip_quotes=self.config.strip_quotes,
        )
        item = mail_item(
            gmail_id=meta["id"],
            thread_hex=meta.get("threadId"),
            labels=labels,
            mail=mail,
            received=datetime.fromtimestamp(received_ms / 1000, UTC) if received_ms else None,
            settings=self.config,
            extract=lambda content, filename, mime: self.extract(
                content, filename=filename, mime=mime
            ),
            too_large=too_large,
        )
        return item, received

    def close(self) -> None:
        if "api" in self.__dict__:
            self.api.close()
        super().close()


def _header_bytes(data: dict[str, Any]) -> bytes:
    """The message's headers (``format=metadata``) as an RFC 822 header block."""
    headers = (data.get("payload") or {}).get("headers") or []
    lines = [f"{h['name']}: {h['value']}" for h in headers if h.get("name")]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8", "replace")


def _explain(exc: httpx.HTTPStatusError) -> str:
    status = exc.response.status_code
    try:
        message = exc.response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = exc.response.reason_phrase
    if status == 403:
        return (
            f"Google refused access ({message}). Is the Gmail API enabled in your Google "
            "Cloud project, and did you allow reading mail when signing in?"
        )
    return f"Gmail answered {status}: {message}"
