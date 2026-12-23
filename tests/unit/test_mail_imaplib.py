"""ReadOnlyImap on the standard library's real imaplib, against a tiny local server.

The fakes in tests/fakes stand in for imaplib itself, so they can't notice when
imaplib changes what it accepts (Python 3.13.x made ``uid("FETCH", ...)`` take
exactly two arguments, which broke CONDSTORE fetches). This test speaks IMAP over a
socket, so every call goes through imaplib as shipped with the running Python.
"""

import imaplib
import socket
import threading
from collections.abc import Iterator

import pytest

from seekloft.mail.imap import ReadOnlyImap


class _Server:
    """Answers one connection: LOGIN, CAPABILITY, EXAMINE, UID FETCH and LOGOUT."""

    def __init__(self) -> None:
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.lines: list[str] = []
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        conn, _ = self.sock.accept()
        with conn, conn.makefile("rwb") as f:
            f.write(b"* OK [CAPABILITY IMAP4rev1 CONDSTORE] ready\r\n")
            f.flush()
            for raw in f:
                line = raw.decode().rstrip("\r\n")
                self.lines.append(line)
                tag, _, command = line.partition(" ")
                verb = command.split(" ", 2)
                if verb[0] == "CAPABILITY":
                    f.write(b"* CAPABILITY IMAP4rev1 CONDSTORE\r\n")
                elif verb[0] == "EXAMINE":
                    f.write(b"* 2 EXISTS\r\n* OK [UIDVALIDITY 7] ok\r\n")
                    f.write(b"* OK [HIGHESTMODSEQ 60] ok\r\n")
                elif verb[:2] == ["UID", "FETCH"]:
                    if "CHANGEDSINCE" in command:
                        f.write(b"* 2 FETCH (UID 4 FLAGS (\\Seen) MODSEQ (60))\r\n")
                    else:
                        f.write(b"* 1 FETCH (UID 3 FLAGS ())\r\n")
                        f.write(b"* 2 FETCH (UID 4 FLAGS (\\Seen))\r\n")
                elif verb[0] == "LOGOUT":
                    f.write(b"* BYE bye\r\n" + tag.encode() + b" OK done\r\n")
                    f.flush()
                    return
                f.write(tag.encode() + b" OK done\r\n")
                f.flush()


@pytest.fixture
def imap() -> Iterator[tuple[ReadOnlyImap, _Server]]:
    server = _Server()
    conn = imaplib.IMAP4("127.0.0.1", server.port, timeout=5)
    client = ReadOnlyImap(conn)
    client.login("kim", "secret")
    client.condstore = True  # ENABLE is not part of this test
    client.examine("INBOX")
    yield client, server
    client.logout()
    server.thread.join(5)
    server.sock.close()


def test_condstore_fetch_goes_through_real_imaplib(imap: tuple[ReadOnlyImap, _Server]) -> None:
    client, server = imap
    msgs = client.fetch("1:4", "(UID FLAGS)", changed_since=50)
    assert [m["UID"] for m in msgs] == [4]
    sent = "UID FETCH 1:4 (UID FLAGS) (CHANGEDSINCE 50)"
    assert any(line.endswith(sent) for line in server.lines)
    # The untagged answers were consumed: the next plain fetch sees only its own.
    assert [m["UID"] for m in client.fetch([3, 4], "(UID FLAGS)")] == [3, 4]
