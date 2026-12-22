"""Security regressions through the web application's real routes."""

import re
import sqlite3

import pytest
from mtw.locking import busy
from flask import Flask

from application.main import validate_security_config


@pytest.mark.parametrize(
    "field", ["CSRF_DISABLE", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE"]
)
def test_production_rejects_insecure_configuration(field):
    app = Flask(__name__)
    app.config.update(
        CSRF_DISABLE=False, SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True
    )
    validate_security_config(app)
    app.config[field] = field == "CSRF_DISABLE"
    with pytest.raises(ValueError, match="Production requires CSRF"):
        validate_security_config(app)
    validate_security_config(app, allow_insecure=True)
    app.debug = True
    validate_security_config(app)


@pytest.mark.parametrize(
    "change", ["disabled", "locked", "viewer", "password", "username", "delete"]
)
def test_account_changes_revoke_existing_session(web_client, web_app, account, change):
    assert web_client.post("/login/", data=account).status_code == 302
    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        if change == "delete":
            db.execute("delete from users")
        elif change in ("disabled", "locked", "viewer"):
            db.execute("update users set ugroup = ?", [change])
        elif change == "password":
            db.execute("update users set passwd = ?", ["changed-hash"])
        else:
            db.execute("update users set username = ?", ["renamed"])
    # Account management also has to revalidate the session before a write.
    response = web_client.post("/user/update", data={})
    assert response.status_code == 302
    assert response.location.endswith("/login/")
    with web_client.session_transaction() as session:
        assert not session.get("logged_in")


def test_unchanged_account_keeps_access(web_client, account):
    assert web_client.post("/login/", data=account).status_code == 302
    assert (
        web_client.post("/settings/set_style/", data={"theme": "flatly"}).status_code
        == 302
    )
    with web_client.session_transaction() as session:
        assert session["logged_in"]
        assert session["theme"] == "flatly"


@pytest.mark.parametrize("role", ["disabled", "locked"])
def test_disabled_login_shows_message_and_records_failure(
    web_client, web_app, account, role
):
    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        db.execute("update users set ugroup = ?", [role])
    response = web_client.post("/login/", data=account)
    assert response.status_code == 200
    assert f"Your account has been {role}." in response.text
    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        assert db.execute(
            "select tstate from audit where event = 'login'"
        ).fetchone() == ("failed",)
    with web_client.session_transaction() as session:
        assert not session.get("logged_in")


def test_admin_credential_change_revokes_session(web_client, web_app, monkeypatch):
    data = {"username": "admin", "password": "admin-test-password", "isadmin": "yes"}
    assert web_client.post("/login/", data=data).status_code == 302
    monkeypatch.setitem(web_app.config, "ADMINPASS", "changed-hash")
    assert web_client.post("/user/add", data={}).location.endswith("/login/")


def test_logout_requires_post_and_csrf(web_client, web_app, account):
    assert web_client.post("/login/", data=account).status_code == 302
    web_client.environ_base.pop("HTTP_X_CSRFTOKEN")
    assert web_client.get("/logout/").status_code == 405
    assert web_client.post("/logout/").status_code == 403
    with web_client.session_transaction() as session:
        assert session["logged_in"]
    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        assert not db.execute("select 1 from audit where event = 'logout'").fetchone()

    page = web_client.get("/audit/")
    assert page.status_code == 200
    form = re.search(
        r'<form action="/logout/" method="post">(.*?)</form>', page.text, re.S
    )
    assert form
    name = web_app.config["CSRF_COOKIE_NAME"]
    token = re.search(rf'name="{re.escape(name)}"\s+value="([^"]+)"', form[1])
    assert token
    response = web_client.post("/logout/", data={name: token[1]})
    assert response.status_code == 302
    assert response.location == "/login/"
    with web_client.session_transaction() as session:
        assert not session.get("logged_in")
    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        assert db.execute(
            "select tstate from audit where event = 'logout'"
        ).fetchall() == [("success",)]


@pytest.mark.parametrize(
    "path,expected",
    [
        ("/audit/?year=bad", None),
        ("/approve/?year=bad", None),
        ("/report/?year=bad", "2026"),
        ("/report/year:bad", "2026"),
        ("/audit/?year=2025", 2025),
        ("/approve/?year=2025", 2025),
        ("/report/?year=2025", "2025"),
        ("/report/year:2025?year=bad", "2025"),
    ],
)
def test_year_filters(web_client, account, monkeypatch, path, expected):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setattr(routes.mdb, "getTargetYears", lambda: [2025, 2026])
    monkeypatch.setattr(
        routes, "render_template", lambda template, **context: {"year": context["year"]}
    )
    response = web_client.get(path)
    assert response.status_code == 200
    assert response.json == {"year": expected}


def test_login_rate_limit_counts_posts_per_client(web_client, monkeypatch):
    from application.modules import routes

    monkeypatch.setattr(routes, "render_template", lambda *args, **kwargs: "Login")
    for _ in range(12):
        assert web_client.get("/login/").status_code == 200
    for _ in range(10):
        # A failed login clears the session, including its CSRF token.
        web_client.get("/login/")
        web_client.environ_base["HTTP_X_CSRFTOKEN"] = web_client.get_cookie(
            web_client.application.config["CSRF_COOKIE_NAME"]
        ).value
        assert (
            web_client.post(
                "/login/", data={"username": "missing", "password": "bad"}
            ).status_code
            == 200
        )
    web_client.get("/login/")
    web_client.environ_base["HTTP_X_CSRFTOKEN"] = web_client.get_cookie(
        web_client.application.config["CSRF_COOKIE_NAME"]
    ).value
    assert (
        web_client.post(
            "/login/", data={"username": "missing", "password": "bad"}
        ).status_code
        == 429
    )
    assert (
        web_client.post(
            "/login/",
            data={"username": "missing", "password": "bad"},
            environ_overrides={"REMOTE_ADDR": "192.0.2.2"},
        ).status_code
        == 200
    )


@pytest.mark.parametrize("action", ["lock", "unlock"])
@pytest.mark.parametrize(
    "role,owner,status",
    [
        ("viewer", "", 403),
        ("editor", "2___other", 403),
        ("contributor", "2___other", 403),
        ("editor", "1___reviewer", 302),
        ("contributor", "", 302),
        ("manager", "2___other", 302),
    ],
)
def test_lock_roles_and_ownership(
    web_client, web_app, account, monkeypatch, action, role, owner, status
):
    from application.modules import routes

    with sqlite3.connect(web_app.config["DATABASE"]) as db:
        db.execute("update users set ugroup = ?", [role])
    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(
        routes.sparql, "parseDescriptor", lambda data: {"lockedBy": owner}
    )
    calls = []
    monkeypatch.setattr(
        routes.sparql, "updateTriple", lambda **kwargs: calls.append(kwargs) or False
    )
    response = web_client.post(
        "/update_clipboard/dui:D000001", data={"action": action, "label": "Test"}
    )
    assert response.status_code == status
    assert len(calls) == (1 if status == 302 else 0)


def test_database_maintenance_blocks_lock_changes(web_client, web_app, account):
    from pathlib import Path

    assert web_client.post("/login/", data=account).status_code == 302
    Path(web_app.config["TEMP_DIR"], "_lockdb.lock").write_text("maintenance")
    assert (
        web_client.post(
            "/update_clipboard/dui:D000001", data={"action": "lock"}
        ).status_code
        == 403
    )


def test_identifier_allocation_requires_post_and_csrf(web_client, web_app, monkeypatch):
    from application.modules import routes

    assert (
        web_client.post(
            "/login/",
            data={
                "username": "admin",
                "password": "admin-test-password",
                "isadmin": "yes",
            },
        ).status_code
        == 302
    )
    path = "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
    assert web_client.get(path).status_code == 405
    web_client.environ_base.pop("HTTP_X_CSRFTOKEN")
    assert web_client.post(path).status_code == 403
    web_client.get("/login/")
    csrf_cookie = web_client.get_cookie(web_app.config["CSRF_COOKIE_NAME"])
    assert csrf_cookie is not None
    calls = []
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": []}},
    )
    monkeypatch.setattr(
        routes.sparql, "updateTriple", lambda **kwargs: calls.append(kwargs) or True
    )
    response = web_client.post(
        path, data={web_app.config["CSRF_COOKIE_NAME"]: csrf_cookie.value}
    )
    assert response.status_code == 302
    assert calls[0]["predicate"] == "mesht:identifier"


@pytest.mark.parametrize(
    "path,data",
    [
        ("/update_concept/dui:D000001/pref:M000001", {"action": "update"}),
        ("/update_note/dui:D000001", {}),
        ("/update_scopenote/dui:D000001", {}),
    ],
)
@pytest.mark.parametrize(
    "owner,maintenance,status",
    [
        ("", False, 302),
        ("1___reviewer", False, 302),
        ("2___other", False, 302),
        ("", True, 403),
        ("2___other", True, 403),
    ],
)
def test_edits_respect_maintenance_but_descriptor_flags_are_advisory(
    web_client, web_app, account, monkeypatch, path, data, owner, maintenance, status
):
    from pathlib import Path
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    if maintenance:
        Path(web_app.config["TEMP_DIR"], "_lockdb.lock").write_text("maintenance")
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(
        routes.sparql, "parseDescriptor", lambda data: {"lockedBy": owner}
    )
    assert web_client.post(path, data=data).status_code == status


def test_note_edit_allows_another_users_descriptor_flag(
    web_client, web_app, account, monkeypatch
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "DESC_NOTES", ["annotation"])
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setattr(routes.sparql, "note_value", lambda *a: "Old note")
    owner = {"lockedBy": ""}
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(routes.sparql, "parseDescriptor", lambda data: owner)
    calls = []
    monkeypatch.setattr(
        routes.sparql, "updateTriple", lambda **kwargs: calls.append(kwargs) or True
    )
    data = {
        "predicate": "annotation",
        "label": "Test",
        "tnote_changed": "true",
        "tnote": "New note",
        "tnote_original": "Old note",
    }
    path = "/update_note/dui:D000001"
    assert web_client.post(path, data=data).status_code == 302
    owner["lockedBy"] = "2___other"
    assert web_client.post(path, data=data).status_code == 302
    assert len(calls) == 2


@pytest.mark.parametrize("role", ["manager", "admin"])
def test_privileged_edit_allows_another_users_descriptor_flag(
    web_client, web_app, account, monkeypatch, role
):
    from application.modules import routes

    if role == "admin":
        login = {
            "username": "admin",
            "password": "admin-test-password",
            "isadmin": "yes",
        }
    else:
        with sqlite3.connect(web_app.config["DATABASE"]) as db:
            db.execute("update users set ugroup = ?", [role])
        login = account
    assert web_client.post("/login/", data=login).status_code == 302
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(
        routes.sparql, "parseDescriptor", lambda data: {"lockedBy": "2___other"}
    )
    assert web_client.post("/update_note/dui:D000001").status_code == 302


@pytest.mark.parametrize(
    "result,status", [(None, 503), ({"results": {"bindings": []}}, 404)]
)
def test_edit_fails_closed_when_descriptor_is_unavailable(
    web_client, account, monkeypatch, result, status
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", lambda *a, **k: result)
    assert web_client.post("/update_note/dui:D000001").status_code == status


@pytest.mark.parametrize(
    "result",
    [
        None,
        {},
        {"results": {}},
        {"results": {"bindings": None}},
        {"results": {"bindings": {}}},
    ],
)
def test_identifier_lookup_failure_blocks_allocation(
    web_client, web_app, monkeypatch, result
):
    from pathlib import Path
    from application.modules import routes
    from shared.utils import getLockFpath

    login = {"username": "admin", "password": "admin-test-password", "isadmin": "yes"}
    assert web_client.post("/login/", data=login).status_code == 302
    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", lambda *a, **k: result)
    monkeypatch.setattr(
        routes.sparql,
        "updateTriple",
        lambda **kwargs: pytest.fail("Unexpected RDF write"),
    )
    path = "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
    assert web_client.post(path).status_code == 503
    assert '"cpid_count": 0' in Path(web_app.config["pid_counter_file"]).read_text()
    with web_app.app_context():
        assert not busy(getLockFpath("cpid"))
        assert not routes.mdb.getAuditForItem("D000001")


def test_identifier_audit_failure_preserves_issued_counter(
    web_client, web_app, monkeypatch
):
    from pathlib import Path
    from application.modules import routes

    login = {"username": "admin", "password": "admin-test-password", "isadmin": "yes"}
    assert web_client.post("/login/", data=login).status_code == 302
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *a, **k: {"results": {"bindings": []}},
    )
    monkeypatch.setattr(routes.sparql, "updateTriple", lambda **kwargs: True)
    monkeypatch.setattr(routes.mdb, "_write", lambda statement: "Database error")
    path = "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
    assert web_client.post(path).status_code == 302
    assert "F20260001" in Path(web_app.config["pid_counter_file"]).read_text()
    with web_client.session_transaction() as session:
        [(category, message)] = session["_flashes"]
        assert category == "danger"
        assert "create_pid" in message


def test_identifier_allocation_serializes_overlapping_requests(
    web_client, web_app, monkeypatch
):
    from pathlib import Path
    from application.modules import routes
    from shared.utils import getLockFpath

    assert (
        web_client.post(
            "/login/",
            data={
                "username": "admin",
                "password": "admin-test-password",
                "isadmin": "yes",
            },
        ).status_code
        == 302
    )
    first = "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
    second = "/add_cpid/dui:D000002/cui:00000000-0000-0000-0000-000000000002"
    calls = []

    def lookup(*args, **kwargs):
        assert busy(getLockFpath("cpid"))
        if not calls:
            response = web_client.post(second)
            assert response.status_code == 409
            assert busy(getLockFpath("cpid"))
        return {"results": {"bindings": []}}

    def update(**kwargs):
        assert busy(getLockFpath("cpid"))
        calls.append(kwargs["value"])
        return True

    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", lookup)
    monkeypatch.setattr(routes.sparql, "updateTriple", update)
    assert web_client.post(first).status_code == 302
    with web_app.app_context():
        assert not busy(getLockFpath("cpid"))
    assert web_client.post(second).status_code == 302
    assert calls == ["F20260001", "F20260002"]
    counter = Path(web_app.config["pid_counter_file"]).read_text()
    assert all(value in counter for value in calls)


def test_identifier_allocation_releases_lock_after_failure(
    web_client, web_app, monkeypatch
):
    from application.modules import routes
    from shared.utils import getLockFpath

    assert (
        web_client.post(
            "/login/",
            data={
                "username": "admin",
                "password": "admin-test-password",
                "isadmin": "yes",
            },
        ).status_code
        == 302
    )

    def fail(*args, **kwargs):
        assert busy(getLockFpath("cpid"))
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", fail)
    with pytest.raises(RuntimeError, match="lookup failed"):
        web_client.post(
            "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
        )
    with web_app.app_context():
        assert not busy(getLockFpath("cpid"))


@pytest.mark.parametrize("approved", ["true", "false"])
@pytest.mark.parametrize(
    "event", ["set_notrx", "delete_concept", "delete_scopeNoteTrx", "insert_note"]
)
def test_maintenance_blocks_audit_changes_before_any_write(
    web_client, web_app, account, monkeypatch, approved, event
):
    import json
    from pathlib import Path
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    with web_app.app_context():
        apid = routes.mdb.addAudit(
            "reviewer",
            event=event,
            dui="D000001",
            tstate="pending",
            params=json.dumps(
                {
                    "curi": "http://id.nlm.nih.gov/mesh/M000001",
                    "predicate": "scopeNote",
                    "old": {"terms": []} if event == "set_notrx" else "Previous note",
                }
            ),
        )["apid"]
        original = routes.mdb.getAuditRecord(apid)
    Path(web_app.config["TEMP_DIR"], "_lockdb.lock").write_text("maintenance")

    def unexpected_write(*args, **kwargs):
        pytest.fail("Maintenance must block both RDF and audit writes")

    monkeypatch.setattr(routes.mdb, "updateAuditResolved", unexpected_write)
    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", unexpected_write)
    monkeypatch.setattr(routes.sparql, "updateTriple", unexpected_write)
    response = web_client.post(
        "/update_audit/",
        data={"dui": "D000001", "apid": apid, "approved": approved, "event": event},
    )
    assert response.status_code == 403
    with web_app.app_context():
        assert routes.mdb.getAuditRecord(apid) == original


def test_maintenance_blocks_identifier_allocation(web_client, web_app, monkeypatch):
    from pathlib import Path
    from application.modules import routes

    assert (
        web_client.post(
            "/login/",
            data={
                "username": "admin",
                "password": "admin-test-password",
                "isadmin": "yes",
            },
        ).status_code
        == 302
    )
    Path(web_app.config["TEMP_DIR"], "_lockdb.lock").write_text("maintenance")

    def unexpected_allocation(*args, **kwargs):
        pytest.fail("Maintenance must block identifier allocation")

    monkeypatch.setattr(routes.mtu, "concept_identifier_lock", unexpected_allocation)
    response = web_client.post(
        "/add_cpid/dui:D000001/cui:00000000-0000-0000-0000-000000000001"
    )
    assert response.status_code == 403


@pytest.mark.parametrize("maintenance", [False, True])
@pytest.mark.parametrize("owner", ["", "1___reviewer", "2___other"])
@pytest.mark.parametrize(
    "template,control",
    [
        ("modals/add-concept.html", 'name="propose"'),
        ("modals/edit-concept.html", 'name="propose"'),
        ("modals/edit-concept.html", 'data-target="#deleteConcept"'),
        ("modals/edit-note.html", 'id="noteSubmit"'),
        ("modals/edit-scopenote.html", 'id="editScopeNoteSave"'),
    ],
)
def test_edit_controls_respect_maintenance_and_descriptor_ownership(
    web_app, monkeypatch, template, control, maintenance, owner
):
    import re
    from flask import render_template, session

    monkeypatch.setitem(web_app.config, "TARGET_LANG", "cs")
    with web_app.test_request_context("/"):
        session.update(ugroup="editor", userid=1, uname="reviewer")
        html = render_template(
            template,
            dui="D000001",
            descriptor={
                "lockedBy": owner,
                "labels": {
                    "en": "Test",
                    "target": "Translation",
                    "prefCui": "M000001",
                    "dtype": "Descriptor",
                },
            },
            item={
                "cui": "M000001",
                "rc": "http://id.nlm.nih.gov/mesh/M000001",
                "label": "Test",
                "lang": "cs",
                "rel": "narrowerConcept",
                "terms": {"en": [], "target": []},
                "active": "true",
            },
            isDbLocked=lambda: maintenance,
            getLockedBy=lambda *args: "1___reviewer",
            random_id=lambda: "test-row",
        )
    button = next(
        (tag for tag in re.findall(r"<button\b[^>]*>", html) if control in tag), None
    )
    usable = (
        button is not None and "disabled" not in button and "invisible" not in button
    )
    assert usable == (not maintenance and owner in ("", "1___reviewer"))


@pytest.mark.parametrize("maintenance", [False, True])
@pytest.mark.parametrize(
    "role", ["admin", "manager", "editor", "contributor", "viewer"]
)
def test_delete_confirmation_respects_maintenance_and_roles(web_app, role, maintenance):
    from flask import render_template, session

    with web_app.test_request_context("/"):
        session["ugroup"] = role
        html = render_template(
            "modals/delete-concept.html", isDbLocked=lambda: maintenance
        )
    assert ('id="target-form"' in html) == (
        not maintenance and role in ("admin", "manager", "editor")
    )
    assert ('id="target-form-purge"' in html) == (
        not maintenance and role in ("admin", "manager")
    )
    assert ">Cancel</button>" in html
