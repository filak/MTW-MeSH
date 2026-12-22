"""Long operations remain visible and stop reporting after failure or completion."""

import logging
from threading import Event

import pytest

from mtw import progress as reporting


def test_long_phase_reports_activity_and_elapsed_time(monkeypatch, caplog):
    monkeypatch.setattr(reporting, "INTERVAL_SECONDS", 0.01)
    logger = logging.getLogger("mtw.progress-test")
    seen = Event()

    class Activity(logging.Handler):
        def emit(self, record):
            if "still running" in record.getMessage():
                seen.set()

    handler = Activity()
    logger.addHandler(handler)
    try:
        with (
            caplog.at_level(logging.INFO),
            reporting.progress(logger, "Converting RDF"),
        ):
            assert seen.wait(2), "A long phase must report activity before completion"
    finally:
        logger.removeHandler(handler)
    messages = [record.getMessage() for record in caplog.records]
    assert messages[0] == "Converting RDF started"
    assert "still running" in " ".join(messages)
    assert "elapsed" in " ".join(messages)
    assert messages[-1].startswith("Converting RDF completed")


@pytest.mark.parametrize(
    "error,status",
    [(ValueError("invalid"), "failed"), (KeyboardInterrupt(), "interrupted")],
)
def test_unsuccessful_phase_never_reports_completion(caplog, error, status):
    with caplog.at_level(logging.INFO), pytest.raises(type(error)):
        with reporting.progress(
            logging.getLogger("mtw.progress-test"), "Validating RDF"
        ):
            raise error
    assert f"Validating RDF {status}" in caplog.text
    assert "completed" not in caplog.text
