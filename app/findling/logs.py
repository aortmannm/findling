"""Structured logging: one JSON object per line, or readable text for a terminal."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Literal

from findling import legacy

LogFormat = Literal["json", "text"]

# Attributes every LogRecord has; anything else was passed via ``extra=`` and is logged as a field.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    """Readable lines; context passed via ``extra=`` is appended as ``key=value``."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        extra = {k: v for k, v in vars(record).items() if k not in _STANDARD}
        if not extra:
            return line
        context = " ".join(f"{k}={v}" for k, v in extra.items())
        head, sep, trace = line.partition("\n")
        return f"{head} {context}{sep}{trace}"


def configure_logging(level: str = "INFO", fmt: LogFormat = "json") -> None:
    handler = logging.StreamHandler(sys.stderr)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(TextFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # One line per HTTP request drowns everything else; failures are logged by callers.
    logging.getLogger("httpx").setLevel(max(root.level, logging.WARNING))
    legacy.report()
