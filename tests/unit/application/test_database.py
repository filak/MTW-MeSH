"""Database compatibility against the original SQLite schema and report views."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy import create_engine, insert
from sqlalchemy.dialects import mssql, postgresql
from sqlalchemy.schema import CreateTable

from application.modules import database as mdb
from application.modules.auth import check_pwd
from application.modules.database_setup import (
    DatabaseValidationError,
    UTCMigrationRequired,
    configure_database,
    database_url,
    initialize_database,
    validate_database,
)
from application.modules.extensions import db
from application.modules.models import Audit, User
from application.modules.database_migrations import upgrade_database


@pytest.mark.parametrize("error_type", [UTCMigrationRequired, DatabaseValidationError])
def test_database_startup_logs_message_without_traceback(
    tmp_path, monkeypatch, capsys, error_type
):
    from application import main

    app = Flask(__name__, instance_path=str(tmp_path))
    context = app.app_context()
    monkeypatch.setattr(app, "app_context", lambda: context)
    monkeypatch.setattr(main, "Flask", lambda *args, **kwargs: app)
    monkeypatch.setattr(main.shared_utils, "getConfig", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        main.shared_utils, "getAdminConfValue", lambda *a, **k: {"ok": True}
    )
    # Configuration must be nonempty so startup reaches database validation.
    monkeypatch.setattr(
        main.shared_utils, "getLocalConfValue", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(main, "load_private_settings", lambda: {})

    def require_migration(app):
        raise error_type("Database requires UTC migration. Run migrate-database first.")

    monkeypatch.setattr(main, "configure_database", require_migration)
    try:
        with pytest.raises(SystemExit) as stopped:
            main.create_app(debug=True)
        assert stopped.value.code == 1
    finally:
        context.pop()
        for handler in app.logger.handlers[:]:
            app.logger.removeHandler(handler)
            handler.close()
    log = (tmp_path / "logs/mtw_server_debug.log").read_text(encoding="utf-8")
    errors = [line for line in log.splitlines() if " - ERROR - " in line]
    assert len(errors) == 1
    assert errors[0].endswith(
        "Database requires UTC migration. Run migrate-database first."
    )
    assert "Traceback" not in log
    console = capsys.readouterr().err
    assert console.count("Database requires UTC migration.") == 1
    assert "Traceback" not in console


@pytest.fixture
def legacy_app(tmp_path):
    path = tmp_path / "existing.db"
    schema = Path(__file__).with_name("legacy_mtw_schema.sql")
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(schema.read_text(encoding="utf-8"))
        connection.executemany(
            "INSERT INTO users (id, username, passwd, firstname, ugroup) VALUES (?, ?, ?, ?, ?)",
            [
                (1, "author", "existing-hash", "Žluťoučký", "contributor"),
                (2, "reviewer", "reviewer-hash", None, "editor"),
            ],
        )
        # Include administrator, deleted-user, nontranslation, and old-year rows.
        for index, (userid, event, state, year, otype, resolver) in enumerate(
            [
                (1, "insert", "pending", 2026, "concept", None),
                (1, "insert", "approved", 2026, "concept", "reviewer"),
                (1, "update", "rejected", 2026, "descriptor", "missing-reviewer"),
                (0, "lock", "locked", 2026, "descriptor", None),
                (9, "update", "pending", 2026, "concept", None),
                (1, "insert", "approved", 2025, "concept", "reviewer"),
                (1, "login", "success", 2026, "user", None),
                (1, "insert", "pending", 2026, "concept", None),
            ]
        ):
            connection.execute(
                "INSERT INTO audit (userid, username, targetyear, event, otype, tstate, resolvedby, apid, dui, opid, created, updated, params, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    userid,
                    "historical-name",
                    year,
                    event,
                    otype,
                    state,
                    resolver,
                    f"audit-{index}",
                    "D000001",
                    "C000001",
                    "2026-01-02T03:04:05",
                    "2026-02-03T04:05:06",
                    '{"old": "é  "}',
                    "  note  ",
                ),
            )
        connection.commit()
    engine = create_engine("sqlite:///" + str(path))
    try:
        upgrade_database(engine, "UTC")
    finally:
        engine.dispose()
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config.update(DATABASE=str(path), DATABASE_TYPE="sqlite", TARGET_YEAR="2026")
    configure_database(app)
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _legacy(app, query, parameters=()):
    with closing(sqlite3.connect(app.config["DATABASE"])) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(query, parameters)]


def test_reading_preserves_schema_and_all_values(legacy_app):
    path = Path(legacy_app.config["DATABASE"])
    before = path.read_bytes()
    with legacy_app.app_context():
        validate_database()
        assert mdb.getUserData(userid=1)["firstname"] == "Žluťoučký"
        assert mdb.getUserData(userid=0) is None
        assert mdb.getUserPwd("missing") is None
        assert mdb.getUserAuthState(None) is None
        assert len(mdb.getAuditForItem("D000001", cui="C000001")) == 8
        assert mdb.getAuditRecord("audit-1")["params"] == '{"old": "é  "}'
        assert mdb.getAuditRecord("audit-1")["note"] == "  note  "
        assert mdb.getAuditLocked("D000001") == {"apid": "audit-3"}
    assert path.read_bytes() == before


@pytest.mark.parametrize("view", ["created", "resolved"])
@pytest.mark.parametrize(
    "userid,month", [(None, None), (1, None), (2, "2026-02"), (9, "2026-01")]
)
def test_reports_equal_legacy_views(legacy_app, view, userid, month):
    query = f"SELECT yr_mon, userid, username, event, tstate, cnt, targetyear FROM audit_{view} WHERE targetyear = ?"
    params = [2026]
    if userid:
        query += " AND userid = ?"
        params.append(userid)
    if month:
        query += " AND yr_mon = ?"
        params.append(month)
    query += " ORDER BY yr_mon, userid, event, tstate"
    expected = _legacy(legacy_app, query, params)
    with legacy_app.app_context():
        assert mdb.getReport(view, userid=userid, mon=month) == expected


@pytest.mark.parametrize(
    "function,view,fields,order,args",
    [
        ("getAuditEvent", "audit_event", "event, cnt", "event", ()),
        ("getAuditStatus", "audit_tstate", "tstate, cnt", "tstate", ()),
        (
            "getAuditEventStatus",
            "audit_event_tstate",
            "event, tstate, cnt",
            "tstate",
            ("insert",),
        ),
        (
            "getAuditUserStatus",
            "audit_users_tstate",
            "userid, username, tstate, ugroup, cnt",
            "username, tstate",
            ("1",),
        ),
        (
            "getAuditUsersEvent",
            "audit_users_event",
            "userid, username, event, tstate, ugroup, cnt",
            "username, tstate",
            ("insert", "1"),
        ),
    ],
)
def test_aggregates_equal_legacy_views(legacy_app, function, view, fields, order, args):
    conditions = "targetyear = 2026"
    if function in ("getAuditEventStatus", "getAuditUsersEvent"):
        conditions += " AND event = 'insert'"
    if function in ("getAuditUserStatus", "getAuditUsersEvent"):
        conditions += " AND userid = 1"
    expected = _legacy(
        legacy_app, f"SELECT {fields} FROM {view} WHERE {conditions} ORDER BY {order}"
    )
    with legacy_app.app_context():
        assert getattr(mdb, function)(*args) == expected


def test_months_and_years_equal_legacy_views(legacy_app):
    expected = _legacy(
        legacy_app,
        "SELECT yr_mon FROM audit_created_yr_mon WHERE targetyear=2026 UNION SELECT yr_mon FROM audit_resolved_yr_mon WHERE targetyear=2026 ORDER BY yr_mon",
    )
    with legacy_app.app_context():
        assert mdb.getTargetYears() == [2025, 2026]
        assert mdb.getReportMonth() == [row["yr_mon"] for row in expected]
        assert mdb.getAuditUserStatus() == mdb.getAuditStatus()
        assert mdb.getAuditUsersEvent("insert") == [
            row for row in mdb.getAuditEvent() if row["event"] == "insert"
        ]
        assert mdb.getAuditUserStatus(route="approve") == _legacy(
            legacy_app,
            "SELECT DISTINCT userid, username, ugroup FROM audit_users_tstate WHERE targetyear=2026 ORDER BY username",
        )


def test_writes_passwords_timestamps_and_rollback(legacy_app, caplog):
    with legacy_app.app_context():
        assert mdb.addUser("new", "First", "Last", "password", "editor") is None
        original = mdb.getUserPwd("new")["passwd"]
        assert check_pwd("password", original)
        user = mdb.getUsers()[-1]
        assert (
            mdb.updateUser("new", "Changed", "Last", "", "editor", user["id"]) is None
        )
        assert mdb.getUserPwd("new")["passwd"] == original
        assert mdb.addUser(
            "new", "Secret Name", "Last", "secret-password", "editor"
        ).startswith("Database error : ")
        assert "Secret Name" not in caplog.text
        assert "secret-password" not in caplog.text
        assert mdb.updateUserTheme(user["id"], "darkly") is None
        assert mdb.updateUserParams(user["id"], '{"x": "č"}') is None
        assert mdb.getUserData(userid=user["id"])["theme"] == "darkly"
        record = mdb.addAudit(
            "new",
            userid=user["id"],
            event="insert",
            tstate="pending",
            params="é" * 10000,
        )
        assert record["status"] == "success"
        assert (
            mdb.updateAuditResolved(record["apid"], "approved", "reviewer", "ok")
            is None
        )
        audit = mdb.getAuditRecord(record["apid"])
        assert audit["created"].tzinfo == audit["updated"].tzinfo == timezone.utc
        assert audit["params"] == "é" * 10000
        assert audit["resolvedby"] == "reviewer"
        assert mdb.getAuditResolved(user["id"])[0] == audit
        assert mdb.deleteUser(user["id"]) is None
        assert mdb.getUserData(userid=user["id"]) is None
        assert mdb.getAuditRecord(record["apid"]) == audit


def test_approval_page_filters_pending_by_target_year(
    web_client, web_app, account, monkeypatch
):
    assert web_client.post("/login/", data=account).status_code == 302
    with web_client.session_transaction() as session:
        userid, username = session["userid"], session["uname"]

    pending = {}
    with web_app.app_context():
        for year in ("2025", "2026"):
            monkeypatch.setitem(web_app.config, "TARGET_YEAR", year)
            pending[year] = mdb.addAudit(
                username,
                userid=userid,
                dui="D000001",
                opid="M000001",
                event="update_scopeNote",
                tstate="pending",
            )["apid"]

    path = f"/approve/userid:{userid}/user:{username}/status:pending/event:update_scopeNote"
    for query, selected, excluded in [
        ("?year=2025", "2025", "2026"),
        ("", "2026", "2025"),
        ("?year=bad", "2026", "2025"),
        ("?year=1999", "2026", "2025"),
    ]:
        response = web_client.get(path + query)
        assert response.status_code == 200
        assert pending[selected] in response.text
        assert pending[excluded] not in response.text
        if selected == "2025":
            assert f'href="{path}?year=2025"' in response.text
            assert (
                f'href="/approve/userid:{userid}/user:{username}/status:pending?year=2025"'
                in response.text
            )
            assert (
                'href="/approve/status:pending/event:update_scopeNote?year=2025"'
                in response.text
            )


def test_pending_limits_filters_and_fresh_authentication(legacy_app):
    with legacy_app.app_context():
        assert len(mdb.getAuditPending(userid=1, event="insert")) == 2
        assert mdb.getAuditPending(userid=0, tstate="locked")[0]["apid"] == "audit-3"
        assert (
            mdb.getAuditPending(userid=1, sort="desc", limit=1)[0]["apid"] == "audit-7"
        )
        assert mdb.getUserAuthState(1)["ugroup"] == "contributor"
        db.session.remove()
        with closing(sqlite3.connect(legacy_app.config["DATABASE"])) as connection:
            connection.execute("UPDATE users SET ugroup='disabled' WHERE id=1")
            connection.commit()
        assert mdb.getUserAuthState(1)["ugroup"] == "disabled"


def test_missing_and_incomplete_database_fail_without_creating_file(tmp_path):
    path = tmp_path / "missing.db"
    app = Flask(__name__)
    app.config["DATABASE"] = str(path)
    with pytest.raises(ValueError, match="does not exist"):
        configure_database(app)
    assert not path.exists()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    with pytest.raises(ValueError, match="Missing columns"):
        configure_database(app)
    with app.app_context():
        db.engine.dispose()


def test_initialization_refuses_existing_tables(legacy_app):
    with (
        legacy_app.app_context(),
        pytest.raises(ValueError, match="already contains tables"),
    ):
        initialize_database()


@pytest.mark.parametrize("table", ["users", "audit"])
def test_new_sqlite_initialization_retains_triggers_and_defaults(tmp_path, table):
    app = Flask(__name__, instance_path=str(tmp_path))
    path = tmp_path / "new.db"
    app.config.update(DATABASE=str(path), DATABASE_TYPE="sqlite", TARGET_YEAR=2026)
    configure_database(app, initialize=True)
    try:
        with app.app_context():
            initialize_database()
            assert mdb.addUser("new", "First", "Last", "password", "editor") is None
            assert mdb.getUserData(username="new")["updated"].tzinfo == timezone.utc
        with closing(sqlite3.connect(path)) as connection:
            triggers = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY name"
            ).fetchall()
            assert triggers == [("audit_upd_trig",), ("users_upd_trig",)]
            if table == "audit":
                connection.execute(
                    "INSERT INTO audit (userid, username, targetyear, event, otype) "
                    "VALUES (1, 'new', 2026, 'insert', 'concept')"
                )
            else:
                connection.execute(
                    "INSERT INTO users (username, passwd) VALUES ('raw', 'hash')"
                )
            created, default_updated = connection.execute(
                f"SELECT created, updated FROM {table} ORDER BY id DESC LIMIT 1"
            ).fetchone()
            for value in (created, default_updated):
                assert (
                    abs(
                        (
                            datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
                            - datetime.now(timezone.utc)
                        ).total_seconds()
                    )
                    < 10
                )
            for column in ("created", "updated"):
                with pytest.raises(sqlite3.IntegrityError):
                    connection.execute(f"UPDATE {table} SET {column}=NULL")
            connection.execute(
                f"UPDATE {table} SET updated='2000-01-01 00:00:00.000000'"
            )
            assert (
                connection.execute(f"SELECT updated FROM {table}").fetchone()[0]
                == "2000-01-01 00:00:00.000000"
            )
            connection.execute(f"UPDATE {table} SET username='Changed' WHERE id=1")
            updated = connection.execute(
                f"SELECT updated FROM {table} WHERE id=1"
            ).fetchone()[0]
            assert updated != "2000-01-01 00:00:00.000000"
            assert (
                abs(
                    (
                        datetime.fromisoformat(updated).replace(tzinfo=timezone.utc)
                        - datetime.now(timezone.utc)
                    ).total_seconds()
                )
                < 10
            )
            connection.commit()
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_resolved_report_groups_by_reviewer_instead_of_author(legacy_app):
    with legacy_app.app_context():
        # Same author, month, event, and state. Different reviewers must have separate counts.
        db.session.execute(
            insert(Audit).values(
                userid=1,
                username="historical-name",
                targetyear=2026,
                event="insert",
                otype="concept",
                tstate="approved",
                resolvedby="missing-reviewer",
                created=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
                updated=datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc),
            )
        )
        db.session.commit()
        rows = [row for row in mdb.getReport("resolved") if row["event"] == "insert"]
        assert [(row["username"], row["cnt"]) for row in rows] == [
            ("missing-reviewer", 1),
            ("reviewer", 1),
        ]
        assert mdb.getReport("resolved", userid=2)[0]["cnt"] == 1


@pytest.mark.parametrize("dialect", [mssql.dialect(), postgresql.dialect()])
def test_server_queries_compile_without_sqlite_functions(
    legacy_app, monkeypatch, dialect
):
    statements = []

    def collect(statement):
        statements.append(statement)
        return []

    monkeypatch.setattr(
        mdb,
        "db",
        SimpleNamespace(
            engine=SimpleNamespace(dialect=dialect),
            session=SimpleNamespace(scalars=collect),
        ),
    )
    monkeypatch.setattr(mdb, "_rows", collect)
    monkeypatch.setattr(mdb, "_first", collect)
    with legacy_app.app_context():
        mdb.getReport("created")
        mdb.getReport("resolved", userid=2, mon="2026-02")
        mdb.getReportMonth()
        mdb.getTargetYears()
        mdb.getAuditPending(userid=0, sort="desc", limit=10)
        mdb.getAuditResolved(1, limit=1)
        mdb.getAuditUserStatus(route="approve")
        mdb.getAuditUserStatus(userid=1, tstate="pending")
        mdb.getAuditUsersEvent("insert", userid=1)
        mdb.getAuditEventStatus("insert")
        mdb.getAuditEvent()
        mdb.getAuditStatus()
        mdb.getUserPwd("author")
        mdb.getUserData(userid=1)
        mdb.getUsers()
        mdb.getAuditLocked("D000001")
        mdb.getAuditRecord("audit-1")
        mdb.getAuditForItem("D000001")
    compiled = [str(statement.compile(dialect=dialect)) for statement in statements]
    assert len(compiled) == 18
    assert all("strftime" not in sql for sql in compiled)
    if dialect.name == "mssql":
        assert all("LIMIT" not in sql for sql in compiled)
        assert "convert(VARCHAR(7), audit.updated, 126)" in compiled[1]
        assert any("TOP" in sql or "ROW_NUMBER" in sql for sql in compiled)
    else:
        assert all("convert(" not in sql for sql in compiled)
        assert "to_char(timezone(" in compiled[1]
        assert any("LIMIT" in sql for sql in compiled)


def test_mssql_ddl_and_url_keep_unicode_and_independent_name():
    config = dict(
        DATABASE_TYPE="mssql",
        SQLITE_DB="local",
        MSSQL_DB="remote",
        MSSQL_USR="user@name",
        MSSQL_PWD="literal%:@password",
        MSSQL_HOST="localhost",
        MSSQL_PORT=1433,
        MSSQL_DRIVER="ODBC Driver 18 for SQL Server",
        MSSQL_ENCRYPT="no",
        MSSQL_LONGASMAX="yes",
    )
    url = database_url(config)
    assert url.database == "remote"
    assert url.password == config["MSSQL_PWD"]
    assert url.query["LongAsMax"] == "yes"
    for model in (User, Audit):
        ddl = str(CreateTable(model.__table__).compile(dialect=mssql.dialect()))
        assert "IDENTITY" in ddl
        assert "NVARCHAR(max)" in ddl
        assert "AUTOINCREMENT" not in ddl
        assert "DATETIMEOFFSET NOT NULL" in ddl
    sql = str(
        insert(Audit)
        .values(
            userid=0, username="admin", targetyear=2026, event="test", otype="concept"
        )
        .compile(dialect=mssql.dialect())
    )
    assert "INSERT INTO audit" in sql
