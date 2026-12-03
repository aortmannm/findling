import logging

from findling.logs import TextFormatter


def test_text_logs_show_the_context_passed_as_extra() -> None:
    record = logging.makeLogRecord(
        {"name": "findling.sync", "levelname": "INFO", "msg": "sync finished"}
    )
    record.source = "recipes"
    record.indexed = 3
    line = TextFormatter().format(record)
    assert line.endswith("findling.sync: sync finished source=recipes indexed=3")
