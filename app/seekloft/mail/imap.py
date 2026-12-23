"""Read-only IMAP access for mail connectors, on top of the standard library's imaplib.

:class:`ReadOnlyImap` is the only way a connector talks IMAP. It opens mailboxes
with ``EXAMINE`` (read-only, so not even the \\Seen flag can change), sends only
``CAPABILITY``, ``LIST``, ``ENABLE``, ``UID SEARCH`` and ``UID FETCH``, and refuses
fetch items that would mark a message as read (``BODY[...]``, ``RFC822``): bodies
are read with ``BODY.PEEK[]``. There is no method that could store a flag, copy,
move, delete or append anything.

Nothing here is Gmail-specific except where a method says so, so other IMAP
providers can build on it.
"""

import base64
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

type Value = int | bytes | str | list["Value"] | None


class ImapError(RuntimeError):
    """The server refused a command or answered something we can't read."""


type _Answer = tuple[str, list[Any]]


class ImapLike(Protocol):
    """The part of ``imaplib.IMAP4`` used here (tests pass a fake)."""

    capabilities: tuple[str, ...]

    def login(self, user: str, password: str) -> _Answer: ...
    def capability(self) -> _Answer: ...
    def list(self, directory: str = ..., pattern: str = ...) -> _Answer: ...
    def select(self, mailbox: str = ..., readonly: bool = ...) -> _Answer: ...
    def response(self, code: str) -> _Answer: ...
    def uid(self, command: str, *args: str) -> _Answer: ...
    def xatom(self, name: str, *args: str) -> _Answer: ...
    def enable(self, capability: str) -> _Answer: ...
    def logout(self) -> _Answer: ...


@dataclass(frozen=True, slots=True)
class MailboxState:
    uidvalidity: int
    uidnext: int | None
    exists: int
    highestmodseq: int | None  # set when the server has CONDSTORE


#: Fetch items that would set \\Seen; their PEEK forms are fine.
_MARKS_READ = re.compile(r"(?<![.\w])(BODY\[|RFC822(?![.]SIZE)(?:\.TEXT|\.HEADER)?\b)", re.I)


class ReadOnlyImap:
    def __init__(self, conn: ImapLike) -> None:
        self._conn = conn
        self.condstore = False

    def login(self, user: str, password: str) -> None:
        self._ok(self._conn.login(user, password), "LOGIN")
        # Servers (Gmail among them) announce extensions like CONDSTORE only after
        # login, and imaplib keeps the list from the greeting: ask again.
        typ, data = self._conn.capability()
        if typ == "OK" and data and isinstance(data[-1], bytes):
            self._conn.capabilities = tuple(data[-1].decode().upper().split())

    def capabilities(self) -> set[str]:
        return {str(c).upper() for c in self._conn.capabilities}

    def mailboxes(self) -> list[tuple[set[str], str]]:
        """``(flags, raw name)`` of every mailbox; names stay in modified UTF-7."""
        typ, data = self._conn.list()
        self._ok((typ, data), "LIST")
        out = []
        for entry in _join_literals(data):
            tokens = parse_values(entry)
            if len(tokens) < 3 or not isinstance(tokens[0], list):
                continue
            flags = {_text(f).casefold() for f in tokens[0]}
            out.append((flags, _text(tokens[2])))
        return out

    def find_mailbox(self, special_use: str, fallbacks: Iterable[str] = ()) -> str:
        """The mailbox with a SPECIAL-USE flag (``\\All``), whatever its localized name."""
        boxes = self.mailboxes()
        for flags, name in boxes:
            if special_use.casefold() in flags:
                return name
        names = {name for _, name in boxes}
        for name in fallbacks:
            if name in names:
                return name
        raise ImapError(f"no mailbox marked {special_use} on this server")

    def examine(self, mailbox: str) -> MailboxState:
        """Open ``mailbox`` read-only (``EXAMINE``)."""
        if "CONDSTORE" in self.capabilities() and not self.condstore:
            try:
                self._conn.enable("CONDSTORE")
                self.condstore = True
            except Exception:  # an old server: no label change detection, that's all
                self.condstore = False
        typ, data = self._conn.select(_quote(mailbox), readonly=True)
        self._ok((typ, data), "EXAMINE")
        exists = int(data[0]) if data and data[0] is not None else 0
        return MailboxState(
            uidvalidity=self._code_int("UIDVALIDITY") or 0,
            uidnext=self._code_int("UIDNEXT"),
            exists=exists,
            highestmodseq=self._code_int("HIGHESTMODSEQ") if self.condstore else None,
        )

    def search_uids(self, first: int, last: int | str = "*") -> list[int]:
        """UIDs from ``first`` to ``last``; ``n:*`` never returns UIDs below ``n``."""
        typ, data = self._conn.uid("SEARCH", "UID", f"{first}:{last}")
        self._ok((typ, data), "UID SEARCH")
        uids = [int(u) for chunk in data if chunk for u in chunk.split()]
        return sorted(u for u in uids if u >= first)

    def fetch(
        self, uids: Sequence[int] | str, items: str, *, changed_since: int | None = None
    ) -> list[dict[str, Value]]:
        """``UID FETCH`` ``items`` (``"(UID FLAGS BODY.PEEK[])"``); one dict per message,
        keyed by item name as the server answers (``BODY[]`` for ``BODY.PEEK[]``)."""
        if _MARKS_READ.search(items):
            raise ImapError(f"refusing to fetch {items}: it would mark mail as read")
        spec = uids if isinstance(uids, str) else _sequence_set(uids)
        if not spec:
            return []
        if changed_since is None:
            typ, data = self._conn.uid("FETCH", spec, items)
            self._ok((typ, data), "UID FETCH")
        else:
            # imaplib's uid("FETCH") takes exactly a set and the items since the
            # Python 3.13.x/3.14 hardening, so the CONDSTORE modifier goes through
            # xatom; the untagged FETCH answers are then collected with response().
            typ, data = self._conn.xatom(
                "UID", "FETCH", spec, items, f"(CHANGEDSINCE {changed_since})"
            )
            self._ok((typ, data), "UID FETCH")
            _, data = self._conn.response("FETCH")
        return [msg for msg in _fetch_responses(data) if "UID" in msg]

    def logout(self) -> None:
        try:
            self._conn.logout()
        except Exception:  # the connection may already be gone
            return

    def _code_int(self, code: str) -> int | None:
        _, data = self._conn.response(code)
        for value in data or []:
            if value is None:
                continue
            text = value.decode() if isinstance(value, bytes) else str(value)
            match = re.match(r"\s*(\d+)", text)
            if match:
                return int(match.group(1))
        return None

    @staticmethod
    def _ok(result: tuple[str, list[Any]], command: str) -> None:
        typ, data = result
        if typ != "OK":
            detail = b" ".join(d for d in data if isinstance(d, bytes)).decode(errors="replace")
            raise ImapError(f"{command} failed: {detail or typ}")


def fetch_messages(
    imap: ReadOnlyImap,
    sizes: Mapping[int, int],
    *,
    full: str,
    header: str,
    max_message_bytes: int,
    fetch_bytes: int,
) -> Iterator[tuple[dict[str, Value], int | None]]:
    """Messages by UID (``sizes``: UID -> RFC822.SIZE), newest first, with the size of
    any message read by its header only.

    Whole messages (``full``) are fetched in groups of at most ``fetch_bytes``, since
    each answer is held in memory; one above ``max_message_bytes`` is fetched with the
    ``header`` items instead and comes with its size.
    """
    group: list[int] = []
    group_bytes = 0

    def flush() -> Iterator[tuple[dict[str, Value], int | None]]:
        answers = {int(str(m["UID"])): m for m in imap.fetch(group, full)}
        for uid in sorted(answers, reverse=True):
            yield answers.pop(uid), None  # each answer is freed once read

    for uid in sorted(sizes, reverse=True):
        size = sizes[uid]
        if size > max_message_bytes:
            for message in imap.fetch([uid], header):
                yield message, size
            continue
        if group and group_bytes + size > fetch_bytes:
            yield from flush()
            group, group_bytes = [], 0
        group.append(uid)
        group_bytes += size
    if group:
        yield from flush()


def _sequence_set(uids: Sequence[int]) -> str:
    """``[1, 2, 3, 7]`` to ``1:3,7``."""
    ranges: list[str] = []
    ordered = sorted(set(uids))
    start = prev = None
    for uid in [*ordered, None]:
        if start is None:
            start = prev = uid
            continue
        if uid is not None and prev is not None and uid == prev + 1:
            prev = uid
            continue
        ranges.append(str(start) if start == prev else f"{start}:{prev}")
        start = prev = uid
    return ",".join(ranges)


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _text(value: Value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return "" if value is None else str(value)


# -- reading server answers -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Literal:
    data: bytes


def _join_literals(data: Iterable[Any]) -> Iterator[list[bytes | _Literal]]:
    """imaplib's answer list as one part list per response line, literals kept apart.

    imaplib splits a response at each literal: ``(b'1 (BODY[] {5}', b'hello')`` and
    then ``b')'``. A new line starts at a plain bytes element that follows a
    complete line.
    """
    line: list[bytes | _Literal] = []
    open_line = False
    for element in data:
        if element is None:
            continue
        if isinstance(element, tuple):
            if not open_line and line:
                yield line
                line = []
            head, literal = element[0], element[1]
            line.append(re.sub(rb"\{\d+\+?\}$", b"", head))
            line.append(_Literal(literal))
            open_line = True
            continue
        if open_line:
            line.append(element)
            open_line = False
            continue
        if line:
            yield line
        line = [element]
    if line:
        yield line


_ATOM_END = b' ()"\r\n'


def parse_values(parts: Sequence[bytes | _Literal]) -> list[Value]:
    """IMAP data (atoms, numbers, "strings", literals, (lists)) into Python values."""
    tokens: list[Value | tuple[str]] = []
    for part in parts:
        if isinstance(part, _Literal):
            tokens.append(part.data)
            continue
        i = 0
        while i < len(part):
            ch = part[i : i + 1]
            if ch in (b" ", b"\r", b"\n"):
                i += 1
            elif ch in (b"(", b")"):
                tokens.append((ch.decode(),))
                i += 1
            elif ch == b'"':
                j, out = i + 1, bytearray()
                while j < len(part) and part[j : j + 1] != b'"':
                    if part[j : j + 1] == b"\\":
                        j += 1
                    out += part[j : j + 1]
                    j += 1
                tokens.append(bytes(out).decode("utf-8", "replace"))
                i = j + 1
            else:
                j = i
                while j < len(part) and part[j : j + 1] not in _ATOM_END:
                    if part[j : j + 1] == b"[":  # BODY[...] may hold spaces and parens
                        j = part.index(b"]", j)
                    j += 1
                atom = part[i:j].decode("utf-8", "replace")
                tokens.append(
                    None if atom.upper() == "NIL" else int(atom) if atom.isdigit() else atom
                )
                i = j
    values, _ = _nest(tokens, 0)
    return values


def _nest(tokens: list[Value | tuple[str]], i: int) -> tuple[list[Value], int]:
    out: list[Value] = []
    while i < len(tokens):
        token = tokens[i]
        if token == ("(",):
            inner, i = _nest(tokens, i + 1)
            out.append(inner)
        elif token == (")",):
            return out, i + 1
        else:
            assert not isinstance(token, tuple)
            out.append(token)
            i += 1
    return out, i


def _fetch_responses(data: Iterable[Any]) -> Iterator[dict[str, Value]]:
    for line in _join_literals(data):
        values = parse_values(line)
        # "<seq> FETCH (...)" arrives from imaplib as "<seq> (...)"
        body = next((v for v in values if isinstance(v, list)), None)
        if body is None:
            continue
        yield {str(body[k]).upper(): body[k + 1] for k in range(0, len(body) - 1, 2)}


def decode_mutf7(name: str) -> str:
    """Modified UTF-7 (RFC 3501 mailbox and Gmail label names) to text."""
    out, i = [], 0
    while i < len(name):
        if name[i] == "&":
            end = name.find("-", i)
            if end == -1:
                out.append(name[i:])
                break
            if end == i + 1:
                out.append("&")
            else:
                chunk = name[i + 1 : end].replace(",", "/")
                chunk += "=" * (-len(chunk) % 4)
                try:
                    out.append(base64.b64decode(chunk).decode("utf-16-be"))
                except ValueError:
                    out.append(name[i : end + 1])
            i = end + 1
        else:
            out.append(name[i])
            i += 1
    return "".join(out)
