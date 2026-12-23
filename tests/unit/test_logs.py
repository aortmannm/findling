import logging

from seekloft.logs import TextFormatter


def test_text_logs_show_the_context_passed_as_extra() -> None:
    record = logging.makeLogRecord(
        {"name": "seekloft.sync", "levelname": "INFO", "msg": "sync finished"}
    )
    record.source = "recipes"
    record.indexed = 3
    line = TextFormatter().format(record)
    assert line.endswith("seekloft.sync: sync finished source=recipes indexed=3")
