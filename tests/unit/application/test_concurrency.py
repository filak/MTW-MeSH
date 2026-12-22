"""Interleaved requests use the production session store and isolated SQLite."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread
from pathlib import Path

import pytest


@pytest.mark.parametrize("refresh", [True, False])
@pytest.mark.parametrize("modify", [True, False])
def test_logout_wins_against_late_save(
    web_client, web_app, account, monkeypatch, refresh, modify
):
    monkeypatch.setitem(web_app.config, "SESSION_REFRESH_EACH_REQUEST", refresh)
    assert web_client.post("/login/", data=account).status_code == 302
    other = web_app.test_client()
    for key in ("SESSION_COOKIE_NAME", "CSRF_COOKIE_NAME"):
        name = web_app.config[key]
        other.set_cookie(name, web_client.get_cookie(name).value)
    other.environ_base["HTTP_X_CSRFTOKEN"] = web_client.environ_base["HTTP_X_CSRFTOKEN"]
    ready, resume = Event(), Event()
    original = web_app.session_interface.save_session

    def pause(app, session, response):
        if current_thread().name.startswith("late"):
            ready.set()
            assert resume.wait(8)
        return original(app, session, response)

    monkeypatch.setattr(web_app.session_interface, "save_session", pause)
    with ThreadPoolExecutor(1, thread_name_prefix="late") as pool:
        if modify:
            first = pool.submit(
                other.post, "/settings/set_style/", data={"theme": "flatly"}
            )
        else:
            first = pool.submit(other.get, "/new/list:preferred")
        try:
            assert ready.wait(8)
            assert web_client.post("/logout/").status_code == 302
        finally:
            resume.set()
        assert first.result().status_code == (302 if modify else 200)
    for client in (web_client, other):
        assert client.get("/new/list:preferred").location.endswith("/login/")


def test_descriptor_and_maintenance_contention(
    web_client, web_app, account, monkeypatch
):
    from mtw.locking import exclusive
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    path = "/update_clipboard/dui:D000001"
    root = Path(web_app.config["TEMP_DIR"])
    for name in ("descriptor_D000001", "maintenance"):
        with exclusive(root / f"_{name}.lock"):
            assert web_client.post(path, data={"action": "lock"}).status_code == 409
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)
    monkeypatch.setitem(web_app.config, "DESC_NOTES", ["annotation"])
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setattr(routes.sparql, "note_value", lambda *a: "later")
    response = web_client.post(
        "/update_note/dui:D000001",
        data=dict(
            predicate="annotation",
            label="test",
            tnote_changed="true",
            tnote="edit",
            tnote_original="old",
        ),
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "data", [None, "", "{}", '{"cpid_count":false,"issued":[],"issued_for":[]}']
)
def test_unusable_counter_stops_before_rdf(web_client, web_app, data):
    counter = Path(web_app.config["pid_counter_file"])
    counter.unlink()
    if data is not None:
        counter.write_text(data)
    assert (
        web_client.post(
            "/login/",
            data=dict(username="admin", password="admin-test-password", isadmin="yes"),
        ).status_code
        == 302
    )
    assert (
        web_client.post(
            "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
        ).status_code
        == 503
    )
    assert (counter.read_text() if counter.exists() else None) == data


def test_account_and_audit_share_transaction(web_app, web_client):
    from application.modules import database as mdb
    from application.modules.extensions import db
    from sqlalchemy import text

    with web_app.app_context():
        db.session.execute(
            text(
                "CREATE TEMP TRIGGER fail_log BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        )
        try:
            audit = dict(
                username="admin", userid=0, opid="sample", event="insert", params="{}"
            )
            assert mdb.addUser("sample", "sample", "test", "", "editor", audit=audit)
            assert not mdb.getUserData(username="sample")
            assert mdb.deleteUser(999, audit=audit)
        finally:
            db.session.execute(text("DROP TRIGGER IF EXISTS fail_log"))
            db.session.commit()


def test_cache_atomic_add_and_count(tmp_path):
    from application.custom.flask_caching.contrib.filesystemcachemsgspec import (
        FileSystemCacheMsgspec,
    )
    from threading import Barrier

    caches = [FileSystemCacheMsgspec(str(tmp_path)) for _ in range(4)]
    ready = Barrier(4)

    def write(i):
        ready.wait(timeout=5)
        first = caches[i].add("shared", i)
        assert caches[i].set("entry" + str(i), i)
        return first

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(write, range(4))) == 1
    assert caches[0]._file_count == 5
