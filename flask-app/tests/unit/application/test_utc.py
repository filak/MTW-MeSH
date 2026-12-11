"""UTC field, migration, and presentation regressions without live databases."""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest.mock import Mock

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy.dialects import mssql

from application.modules.database_migrations import (
    UTC_REVISION,
    alembic_config,
    current_revision,
    legacy_to_utc,
    source_timezone,
    upgrade_database,
    vacuum_sqlite_database,
)
from application.modules.database_setup import configure_database
from application.modules import database_migrations
from application.modules.models import User
from application.modules.utc_datetime import UTCDateTime, format_utc
from flask import Flask


@pytest.fixture
def historical_database(tmp_path):
    (tmp_path / "db").mkdir()
    path = tmp_path / "db/legacy.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            Path(__file__)
            .with_name("legacy_mtw_schema.sql")
            .read_text(encoding="utf-8")
        )
        connection.execute(
            "INSERT INTO users (id, username, passwd, firstname, params, created, updated) "
            "VALUES (1, 'author', 'unchanged-hash', 'Žluťoučký', ?, ?, ?)",
            ('{"trailing": "  "}', "2026-03-01T00:30:00", "2026-07-01T00:30:00"),
        )
        connection.execute(
            "INSERT INTO audit (userid, username, targetyear, event, otype, created, updated, detail) "
            "VALUES (1, 'author', 2026, 'insert', 'concept', ?, ?, ?)",
            ("2026-03-01T00:30:00", "2026-07-01T00:30:00", "é" * 10000 + "  "),
        )
        connection.execute("CREATE INDEX custom_expression ON users (lower(username))")
        connection.execute("CREATE TABLE observations (value TEXT)")
        connection.execute(
            "CREATE TRIGGER custom_trigger AFTER UPDATE ON users BEGIN INSERT INTO observations VALUES ('changed'); END"
        )
        connection.execute(
            "CREATE VIEW custom_view AS SELECT username, created FROM users"
        )
        connection.execute("UPDATE sqlite_sequence SET seq=100 WHERE name='users'")
        connection.commit()
    engine = sa.create_engine("sqlite:///" + str(path))
    yield path, engine
    engine.dispose()


def test_aware_values_normalize_and_roundtrip_on_sqlite():
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    table = sa.Table(
        "timestamps", metadata, sa.Column("value", UTCDateTime(), nullable=False)
    )
    metadata.create_all(engine)
    try:
        original = datetime(
            2026, 12, 10, 12, 30, 45, 123456, tzinfo=timezone(timedelta(hours=2))
        )
        with engine.begin() as connection:
            connection.execute(table.insert().values(value=original))
            result = connection.execute(sa.select(table.c.value)).scalar_one()
            assert result == original.astimezone(timezone.utc)
            assert result.tzinfo == timezone.utc
            assert (
                connection.exec_driver_sql("SELECT value FROM timestamps").scalar_one()
                == "2026-12-10 10:30:45.123456"
            )
            with pytest.raises(sa.exc.StatementError, match="timezone-aware"):
                connection.execute(table.insert().values(value=datetime(2026, 12, 10)))
    finally:
        engine.dispose()


def test_mssql_utc_type_normalizes_without_losing_timezone():
    field = UTCDateTime()
    dialect = mssql.dialect()
    value = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=2)))
    assert str(field.compile(dialect=dialect)) == "DATETIMEOFFSET"
    assert field.process_bind_param(value, dialect).tzinfo == timezone.utc
    assert field.process_result_value(value, dialect) == value.astimezone(timezone.utc)


@pytest.mark.parametrize(
    "value,error",
    [
        (None, "NULL"),
        ("not-a-date", "Invalid"),
        ("2026-10-25T02:30:00", "Ambiguous"),
        ("2026-03-29T02:30:00", "Nonexistent"),
        ("2026-01-01T00:00:00+00:00", "Expected a legacy"),
    ],
)
def test_historical_conversion_refuses_guessing(value, error):
    with pytest.raises(ValueError, match=error):
        legacy_to_utc(value, ZoneInfo("Europe/Prague"), "users.created id=1")


def test_local_fallback_resolves_rule_based_timezone_and_invalid_names_fail():
    assert source_timezone()
    with pytest.raises(ValueError, match="IANA"):
        source_timezone("invalid/timezone")


def test_migration_preserves_rows_schema_and_sequences(historical_database):
    path, engine = historical_database
    before_bytes = path.read_bytes()
    assert upgrade_database(engine, "Europe/Prague", check=True) == {
        "users": 1,
        "audit": 1,
    }
    assert path.read_bytes() == before_bytes
    with engine.connect() as connection:
        before = {
            table: dict(
                connection.exec_driver_sql(f"SELECT * FROM {table}").mappings().one()
            )
            for table in ("users", "audit")
        }
        objects = dict(
            connection.exec_driver_sql(
                "SELECT name, sql FROM sqlite_master WHERE name LIKE 'custom_%'"
            ).all()
        )
    assert upgrade_database(engine, "Europe/Prague") == {"users": 1, "audit": 1}
    with engine.connect() as connection:
        assert current_revision(connection) == UTC_REVISION
        for table in before:
            after = dict(
                connection.exec_driver_sql(f"SELECT * FROM {table}").mappings().one()
            )
            assert after.pop("created") == "2026-02-28 23:30:00.000000"
            assert after.pop("updated") == "2026-06-30 22:30:00.000000"
            expected = {
                key: value
                for key, value in before[table].items()
                if key not in ("created", "updated")
            }
            assert after == expected
            columns = {
                column["name"]: column
                for column in sa.inspect(connection).get_columns(table)
            }
            assert not columns["created"]["nullable"]
            assert not columns["updated"]["nullable"]
        assert (
            dict(
                connection.exec_driver_sql(
                    "SELECT name, sql FROM sqlite_master WHERE name LIKE 'custom_%'"
                ).all()
            )
            == objects
        )
        assert (
            connection.exec_driver_sql("SELECT COUNT(*) FROM observations").scalar_one()
            == 0
        )
        assert (
            connection.execute(sa.select(User.created)).scalar_one().tzinfo
            == timezone.utc
        )
        assert (
            connection.exec_driver_sql(
                "SELECT strftime('%Y-%m', created) FROM users"
            ).scalar_one()
            == "2026-02"
        )
    unchanged = path.read_bytes()
    assert upgrade_database(engine, "Europe/Prague") == {}
    assert path.read_bytes() == unchanged
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO users (username, passwd) VALUES ('next', 'hash')"
        )
        assert (
            connection.exec_driver_sql(
                "SELECT id FROM users WHERE username='next'"
            ).scalar_one()
            == 101
        )
        connection.exec_driver_sql(
            "UPDATE users SET updated='2000-01-01 00:00:00.000000' WHERE id=1"
        )
        connection.exec_driver_sql("UPDATE users SET firstname='Changed' WHERE id=1")
        stamp = connection.execute(
            sa.select(User.updated).where(User.id == 1)
        ).scalar_one()
        assert abs((stamp - datetime.now(timezone.utc)).total_seconds()) < 10
        assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"


def test_vacuum_reclaims_pages_and_preserves_utc_database(historical_database):
    path, engine = historical_database
    upgrade_database(engine, "Europe/Prague")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO observations VALUES (zeroblob(1048576))"
        )
        connection.exec_driver_sql("DELETE FROM observations")
    with closing(sqlite3.connect(path)) as connection:
        # VACUUM can reorder schema objects. Compare statements without ordering.
        before = sorted(connection.iterdump())
        assert connection.execute("PRAGMA freelist_count").fetchone()[0] > 0
    before_size = path.stat().st_size
    backup = next(path.parent.glob("*.bak"))
    backup_bytes = backup.read_bytes()
    vacuum_sqlite_database(engine)
    assert path.stat().st_size < before_size
    with closing(sqlite3.connect(path)) as connection:
        assert sorted(connection.iterdump()) == before
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA freelist_count").fetchone() == (0,)
    assert backup.read_bytes() == backup_bytes


def test_vacuum_refuses_legacy_database(historical_database):
    path, engine = historical_database
    before = path.read_bytes()
    with pytest.raises(ValueError, match="requires the UTC"):
        vacuum_sqlite_database(engine)
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="only for SQLite"):
        vacuum_sqlite_database(Mock(dialect=Mock(name="mssql")))


def test_invalid_last_table_leaves_everything_unchanged(historical_database):
    path, engine = historical_database
    with engine.begin() as connection:
        connection.exec_driver_sql("UPDATE audit SET created=NULL")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="audit.created id=1"):
        upgrade_database(engine, "Europe/Prague")
    assert path.read_bytes() == before


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
def test_backup_restores_complete_legacy_database(historical_database, journal_mode):
    path, engine = historical_database
    # Keep a connection open so WAL data is not checkpointed on last close.
    with closing(sqlite3.connect(path)) as writer:
        writer.execute(f"PRAGMA journal_mode={journal_mode}")
        writer.execute("INSERT INTO observations VALUES ('before migration')")
        writer.commit()
        before = list(writer.iterdump())
        upgrade_database(engine, "Europe/Prague", check=True)
        assert not list(path.parent.glob("*.bak"))
        upgrade_database(engine, "Europe/Prague")
        backups = list(path.parent.glob("legacy.db.pre-utc-*.bak"))
        assert len(backups) == 1
        restored = path.parent / "restored.db"
        restored.write_bytes(backups[0].read_bytes())
        with closing(sqlite3.connect(restored)) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert list(connection.iterdump()) == before
        restored_engine = sa.create_engine("sqlite:///" + str(restored))
        try:
            assert upgrade_database(restored_engine, "Europe/Prague", check=True) == {
                "users": 1,
                "audit": 1,
            }
        finally:
            restored_engine.dispose()
        backup_bytes = backups[0].read_bytes()
        assert upgrade_database(engine, "Europe/Prague") == {}
        assert list(path.parent.glob("*.bak")) == backups
        assert backups[0].read_bytes() == backup_bytes


def test_docker_migration_backup_is_written_to_host_directory(
    historical_database, tmp_path, monkeypatch
):
    path, engine = historical_database
    directory = tmp_path / "host-backups/db"
    monkeypatch.setenv("MTW_SQLITE_BACKUP_DIR", str(directory))
    with closing(sqlite3.connect(path)) as connection:
        before = list(connection.iterdump())
    upgrade_database(engine, "Europe/Prague")
    backups = list(directory.glob("*.bak"))
    assert len(backups) == 1
    assert not list(path.parent.glob("*.bak"))
    with closing(sqlite3.connect(backups[0])) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert list(connection.iterdump()) == before


@pytest.mark.parametrize("stage", ["create", "copy", "integrity"])
def test_backup_failure_prevents_migration(historical_database, monkeypatch, stage):
    path, engine = historical_database
    before = path.read_bytes()
    connect = sqlite3.connect
    # Open SQLAlchemy's pooled connection before replacing the backup connections.
    with engine.connect():
        pass

    def failing_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)

        class BackupConnection:
            def backup(self, target):
                if stage == "copy":
                    raise OSError("Injected backup failure")
                connection.backup(target.raw)

            def execute(self, query):
                assert query == "PRAGMA integrity_check"
                return Mock(fetchall=lambda: [("corrupt",)])

            def close(self):
                connection.close()

            raw = connection

        return BackupConnection()

    if stage == "create":
        monkeypatch.setattr(
            database_migrations.tempfile,
            "NamedTemporaryFile",
            Mock(side_effect=OSError("Injected creation failure")),
        )
    else:
        monkeypatch.setattr(database_migrations.sqlite3, "connect", failing_connect)
    with pytest.raises((OSError, ValueError), match="Injected|integrity check failed"):
        upgrade_database(engine, "Europe/Prague")
    assert path.read_bytes() == before
    assert not list(path.parent.glob("*.bak"))
    with engine.connect() as connection:
        assert current_revision(connection) is None


@pytest.mark.parametrize("table", ["users", "audit"])
@pytest.mark.parametrize("check", [True, False])
def test_unnamed_sqlite_check_refuses_migration_without_changes(table, check):
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            for name in ("users", "audit"):
                constraint = ", CHECK (length(username) > 0)" if name == table else ""
                connection.exec_driver_sql(
                    f"CREATE TABLE {name} (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "username TEXT, created TEXT, updated TEXT"
                    f"{constraint})"
                )
                connection.exec_driver_sql(
                    f"INSERT INTO {name} (username, created, updated) "
                    "VALUES ('author', '2026-01-01T12:00:00', '2026-01-01T12:00:00')"
                )
            before = list(connection.connection.driver_connection.iterdump())
        with pytest.raises(ValueError, match=f"Unnamed CHECK constraints in {table}"):
            upgrade_database(engine, "UTC", check=check)
        with engine.connect() as connection:
            assert list(connection.connection.driver_connection.iterdump()) == before
            assert current_revision(connection) is None
            with pytest.raises(sa.exc.IntegrityError):
                connection.exec_driver_sql(
                    f"INSERT INTO {table} (username) VALUES ('')"
                )
    finally:
        engine.dispose()


def test_ddl_and_data_roll_back_on_migration_failure(historical_database, monkeypatch):
    path, engine = historical_database
    from alembic import op

    def fail(*args, **kwargs):
        raise RuntimeError("Injected migration failure")

    monkeypatch.setattr(op, "batch_alter_table", fail)
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Injected"):
        upgrade_database(engine, "Europe/Prague")
    assert path.read_bytes() == before
    with engine.connect() as connection:
        assert current_revision(connection) is None
        assert (
            connection.exec_driver_sql(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
            ).scalar_one()
            == 3
        )
    assert len(list(path.parent.glob("legacy.db.pre-utc-*.bak"))) == 1


def test_startup_rejects_legacy_schema_without_modifying_it(historical_database):
    path, engine = historical_database
    app = Flask(__name__)
    app.config.update(DATABASE=str(path), DATABASE_TYPE="sqlite")
    before = path.read_bytes()
    try:
        with pytest.raises(ValueError, match="requires UTC migration"):
            configure_database(app)
    finally:
        from application.modules.extensions import db

        with app.app_context():
            db.engine.dispose()
    assert path.read_bytes() == before


def test_downgrade_is_refused(historical_database):
    path, engine = historical_database
    upgrade_database(engine, "Europe/Prague")
    with engine.begin() as connection, pytest.raises(
        RuntimeError, match="irreversible"
    ):
        command.downgrade(alembic_config(connection), "base")


def test_display_formats_utc_and_rejects_unmarked_values():
    assert (
        format_utc(datetime(2026, 1, 1, 2, tzinfo=timezone(timedelta(hours=2))))
        == "2026-01-01 00:00:00 UTC"
    )
    assert format_utc(None) == ""
    with pytest.raises(ValueError, match="timezone-aware"):
        format_utc(datetime(2026, 1, 1))


def test_local_source_conversion_returns_aware_utc():
    result = legacy_to_utc("2026-01-15T12:00:00", source_timezone(), "local test")
    assert result.tzinfo == timezone.utc


def test_date_without_time_is_not_silently_converted_to_midnight():
    with pytest.raises(ValueError, match="Invalid timestamp"):
        legacy_to_utc("2026-01-01", ZoneInfo("UTC"), "users.created id=1")


def test_migration_cli_checks_by_default_then_upgrades_explicitly(
    historical_database, monkeypatch, capsys
):
    import importlib.util
    import sys

    path, engine = historical_database
    spec = importlib.util.spec_from_file_location(
        "migration_cli", Path(__file__).resolve().parents[3] / "src/migrate-database.py"
    )
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    root = path.parent.parent
    config = root / "migration.ini"
    config.write_text(
        "[appconf]\nSQLITE_DB=legacy\nTIMEZONE=Europe/Prague\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        cli, "Flask", lambda *args, **kwargs: Flask(__name__, instance_path=str(root))
    )
    monkeypatch.setattr(sys, "argv", ["migrate-database", "--vacuum"])
    with pytest.raises(SystemExit) as invalid:
        cli.main()
    assert invalid.value.code == 2
    assert "--vacuum requires --upgrade" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["migrate-database", "--config", str(config)])
    before = path.read_bytes()
    cli.main()
    assert path.read_bytes() == before
    assert "No changes applied" in capsys.readouterr().out
    monkeypatch.setattr(
        sys,
        "argv",
        ["migrate-database", "--config", str(config), "--upgrade", "--vacuum"],
    )
    cli.main()
    assert "Migrated rows" in capsys.readouterr().out
    with engine.connect() as connection:
        assert current_revision(connection) == UTC_REVISION
    cli.main()
    assert "already at the UTC revision" in capsys.readouterr().out
    monkeypatch.setattr(
        sys,
        "argv",
        ["migrate-database", "--config", str(config), "--upgrade", "--vacuum"],
    )
    cli.main()
    capsys.readouterr()

    def fail_vacuum(connection, cursor, statement, parameters, context, executemany):
        if statement == "VACUUM":
            assert not connection.connection.driver_connection.in_transaction
            raise RuntimeError("Injected private driver error")

    from sqlalchemy.engine import Engine

    sa.event.listen(Engine, "before_cursor_execute", fail_vacuum)
    try:
        with pytest.raises(SystemExit) as failed:
            cli.main()
        assert failed.value.code == 1
    finally:
        sa.event.remove(Engine, "before_cursor_execute", fail_vacuum)
    error = capsys.readouterr().err
    assert "migration remains committed" in error
    assert "No migration was committed" not in error
    assert "private driver error" not in error
    with engine.connect() as connection:
        assert current_revision(connection) == UTC_REVISION


def test_template_filter_is_registered_and_formats_datetimes(web_app):
    with web_app.app_context():
        rendered = web_app.jinja_env.from_string("{{ stamp|utc_timestamp }}").render(
            stamp=datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        )
    assert rendered == "2026-12-10 12:00:00 UTC"
