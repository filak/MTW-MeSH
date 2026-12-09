"""Fixtures for isolated source-layout tests."""

import sys
import sqlite3
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    def reject_request(*args, **kwargs):
        raise AssertionError("Unit tests must not use external services")

    monkeypatch.setattr(requests.sessions.Session, "request", reject_request)


@pytest.fixture
def worker_factory(monkeypatch):
    import worker

    monkeypatch.setattr(worker, "configure_log", lambda *args: None)
    monkeypatch.setattr(worker.mtu, "getConfig", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        worker.mtu, "getAdminConfValue", lambda *args, **kwargs: {"API_KEY": "test-key"}
    )
    monkeypatch.setattr(
        worker.mtu,
        "getLocalConfValue",
        lambda *args, **kwargs: {
            "SERVER_NAME": "localhost",
            "WORKER_HOST": "http://127.0.0.1:5903/",
            "WORKER_HEADER": "x-test-token",
            "API_SCOPE": "test-worker",
            "API_STATUS": "private",
            "API_MAX_AGE": 10,
        },
    )
    return worker.create_app


@pytest.fixture(scope="session")
def web_app(tmp_path_factory):
    """Share one web app because route decorators register on the first factory call."""
    from flask.globals import _cv_app
    from application import main
    from application.modules.auth import hash_pwd

    root = tmp_path_factory.mktemp("web")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(main, "configure_log", lambda *args: None)
        patch.setattr(main.shared_utils, "getConfig", lambda *args, **kwargs: object())
        patch.setattr(
            main.shared_utils,
            "getAdminConfValue",
            lambda *args, **kwargs: {
                "ADMINNAME": "admin",
                "ADMINPASS": hash_pwd("admin-test-password"),
                "SECRET_KEY": "unit-test-secret",
                "API_KEY": "unit-test-api-key",
            },
        )
        patch.setattr(
            main.shared_utils,
            "getLocalConfValue",
            lambda *args, **kwargs: {
                "SERVER_NAME": None,
                "WORKER_HOST": "http://127.0.0.1:5903/",
                "DEFAULT_THEME": "slate",
                "ROLES": [
                    "manager",
                    "editor",
                    "contributor",
                    "viewer",
                    "disabled",
                    "locked",
                ],
                "SOURCE_NS": "http://id.nlm.nih.gov/mesh/",
                "TRX_NS_VOCAB": "http://www.medvik.cz/schema/mesh/vocab/#",
                "TARGET_NS": "http://example.test/mesh/",
                "TARGET_YEAR": "2026",
                "PID_PREFIX_CONCEPT": "F",
                "CACHE_TYPE": "NullCache",
                "CACHE_NO_NULL_WARNING": True,
                "SESSION_FILE_DIR": str(root / "sessions"),
                "TEMP_DIR": str(root),
                "CSRF_DISABLE": False,
                "SESSION_COOKIE_SECURE": False,
                "CSRF_COOKIE_SECURE": False,
            },
        )
        app = main.create_app(debug=True)
        _cv_app.get().pop()
    app.config["TESTING"] = True
    yield app


@pytest.fixture
def web_client(web_app, tmp_path, monkeypatch):
    """Use a separate SQLite database and rate limit counters for each test."""
    from application.modules.extensions import limiter

    database = tmp_path / "mtw.db"
    schema = Path(__file__).resolve().parents[1] / "instance/db/mtw_schema.sql"
    with sqlite3.connect(database) as db:
        db.executescript(schema.read_text(encoding="utf-8"))
    monkeypatch.setitem(web_app.config, "DATABASE", str(database))
    monkeypatch.setitem(web_app.config, "TEMP_DIR", str(tmp_path))
    monkeypatch.setitem(web_app.config, "EXP_DIR", str(tmp_path))
    monkeypatch.setitem(
        web_app.config, "pid_counter_file", str(tmp_path / "pid_counter.json")
    )
    with web_app.app_context():
        limiter.reset()
    client = web_app.test_client()
    client.get("/login/")
    token = client.get_cookie(web_app.config["CSRF_COOKIE_NAME"])
    client.environ_base["HTTP_X_CSRFTOKEN"] = token.value
    return client


@pytest.fixture
def account(web_client, web_app):
    from application.modules import database

    with web_app.app_context():
        database.addUser("reviewer", "Review", "User", "test-password", "editor")
    return {"username": "reviewer", "password": "test-password"}
