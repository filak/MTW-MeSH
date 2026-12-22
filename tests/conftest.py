"""Fixtures for isolated source-layout tests."""

import sys
import sqlite3
from contextlib import nullcontext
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
    monkeypatch.setattr(
        worker, "load_private_settings", lambda **kwargs: {"API_AUTH_BASIC": None}
    )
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
    from flask import Flask
    from application import main
    from application.modules.auth import hash_pwd
    from application.modules.database_setup import (
        configure_database,
        initialize_database,
    )
    from application.modules.extensions import db

    root = tmp_path_factory.mktemp("web")
    database = root / "mtw.db"
    setup_app = Flask(__name__)
    setup_app.config.update(DATABASE=str(database), DATABASE_TYPE="sqlite")
    configure_database(setup_app, initialize=True)
    with setup_app.app_context():
        initialize_database()
        db.session.remove()
        db.engine.dispose()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(main, "configure_log", lambda *args: None)
        patch.setattr(main, "load_private_settings", lambda: {"API_AUTH_BASIC": None})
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
                "DATABASE_TYPE": "sqlite",
                "DATABASE": str(database),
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
                "TARGET_LANG": "fr",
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
    app.config["TESTING"] = True
    yield app


@pytest.fixture
def web_client(web_app, tmp_path, monkeypatch, request):
    """Reset the isolated database and rate limit counters for each test."""
    from application.modules.extensions import db, limiter
    from application.modules import term_lookup

    if not request.node.get_closest_marker("real_term_lookup"):
        # Existing route units isolate the new persistent RDF-derived service.
        # Integration regressions opt in to its real locking and storage path.
        monkeypatch.setattr(term_lookup, "edit_session", nullcontext)
        monkeypatch.setattr(
            term_lookup, "filter_conflicts", lambda terms, dui: (terms, [])
        )
        monkeypatch.setattr(term_lookup, "run_update", lambda write, *args: write())

    with web_app.app_context():
        db.session.remove()
        db.engine.dispose()
    with sqlite3.connect(web_app.config["DATABASE"]) as connection:
        connection.execute("DELETE FROM audit")
        connection.execute("DELETE FROM users")
        connection.execute("DELETE FROM sqlite_sequence")
    monkeypatch.setitem(web_app.config, "TEMP_DIR", str(tmp_path))
    monkeypatch.setattr(web_app, "instance_path", str(tmp_path))
    (tmp_path / "_data/out").mkdir(parents=True)
    monkeypatch.setitem(
        web_app.config, "pid_counter_file", str(tmp_path / "pid_counter.json")
    )
    with web_app.app_context():
        limiter.reset()
    (tmp_path / "pid_counter.json").write_text(
        '{"cpid_count": 0, "issued": [], "issued_for": []}', encoding="utf-8"
    )
    client = web_app.test_client()
    client.get("/login/")
    token = client.get_cookie(web_app.config["CSRF_COOKIE_NAME"])
    client.environ_base["HTTP_X_CSRFTOKEN"] = token.value
    yield client
    with web_app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def account(web_client, web_app):
    from application.modules import database

    with web_app.app_context():
        database.addUser("reviewer", "Review", "User", "test-password", "editor")
    return {"username": "reviewer", "password": "test-password"}
