"""Regressions for shared path, authentication, and logging boundaries."""

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from flask import Flask, g
from werkzeug.exceptions import Forbidden

from shared.auth import genApiToken, get_headers_log
from shared.logger import configure_cli_log, configure_log
from shared.utils import safe_join, writeTempLock


def test_safe_join_rejects_sibling_and_absolute_escape(tmp_path):
    base = tmp_path / "exports"
    assert safe_join(base, "nested/file.txt") == base / "nested/file.txt"
    for path in (
        "../exports-other/file.txt",
        str(tmp_path / "exports-other/file.txt"),
        "../file.txt",
    ):
        with pytest.raises(Forbidden):
            safe_join(base, path)


def test_exclusive_lock_acquisition_has_one_owner(tmp_path):
    path = tmp_path / "_stats.lock"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda stat: writeTempLock(path, stat, exclusive=True),
                ["first", "second"],
            )
        )
    assert sorted(results) == [False, True]
    assert path.read_text(encoding="utf-8") in ("first", "second")


def test_worker_host_failure_does_not_log_credentials(worker_factory, caplog):
    app = worker_factory()
    token = genApiToken("test-key", salt="test-worker", data="wrong.example")
    with caplog.at_level(logging.ERROR):
        response = app.test_client().get(
            "/test?token=" + token,
            headers={
                "Authorization": "Basic REVIEW_PLACEHOLDER",
                "x-other-secret": "PRIVATE_PLACEHOLDER",
            },
        )
    assert response.status_code == 403
    assert "Invalid request" in caplog.text
    assert token not in caplog.text
    assert "REVIEW_PLACEHOLDER" not in caplog.text
    assert "PRIVATE_PLACEHOLDER" not in caplog.text
    with app.test_request_context(
        "/?token=PRIVATE_PLACEHOLDER", headers={"Cookie": "session=REVIEW_PLACEHOLDER"}
    ):
        assert get_headers_log() == "method=GET"


def test_production_logs_to_console_and_file_with_process_and_correlation(
    tmp_path, capsys
):
    app = Flask("review-production-logger", instance_path=str(tmp_path))
    configure_log(app)
    assert (tmp_path / "logs" / "app.log").exists()
    with app.test_request_context("/", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}):
        g.correlation_id = "review-correlation"
        app.logger.info("Operational event")
    output = capsys.readouterr().err
    for value in (
        "INFO",
        "MainProcess",
        app.name,
        "192.0.2.1",
        "review-correlation",
        "Operational event",
    ):
        assert value in output
    assert "Operational event" in (tmp_path / "logs" / "app.log").read_text(
        encoding="utf-8"
    )


def test_debug_logging_adds_file_without_duplicate_handlers(tmp_path):
    app = Flask("review-debug-logger", instance_path=str(tmp_path))
    app.debug = True
    configure_log(app, "review")
    configure_log(app, "review")
    app.logger.debug("Diagnostic event")
    files = [
        handler
        for handler in app.logger.handlers
        if isinstance(handler, logging.FileHandler)
    ]
    assert len(files) == 2
    assert len(app.logger.handlers) == 3
    assert "Diagnostic event" in Path(files[0].baseFilename).read_text(encoding="utf-8")
    for handler in app.logger.handlers[:]:
        app.logger.removeHandler(handler)
        handler.close()


def test_cli_logging_writes_rotating_operational_file(tmp_path):
    configure_cli_log(tmp_path)
    logger = logging.getLogger("mtw")
    logger.info("CLI operational event")
    assert "CLI operational event" in (tmp_path / "logs" / "mtw_cli.log").read_text(
        encoding="utf-8"
    )
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
