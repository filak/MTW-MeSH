"""Explicit Alembic migration support. Never called to upgrade at web startup."""

import logging
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from dateutil import tz
from sqlalchemy import String, inspect, text

UTC_REVISION = "0001_utc"
logger = logging.getLogger(__name__)


def source_timezone(name: str = "") -> tzinfo:
    """Resolve historical local time. Never use only today's UTC offset."""
    if name.strip():
        try:
            return ZoneInfo(name.strip())
        except ZoneInfoNotFoundError:
            raise ValueError("TIMEZONE must be a valid IANA timezone") from None
    # python-dateutil and tzdata are existing Arrow runtime dependencies.
    zone = tz.tzwinlocal() if sys.platform == "win32" else tz.gettz()
    if zone is None:
        raise ValueError("Cannot resolve local timezone. Set TIMEZONE explicitly.")
    return zone


def legacy_to_utc(value, zone: tzinfo, location: str) -> datetime:
    """Convert one historical value without guessing missing or DST data."""
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid or NULL timestamp at {location}") from None
    if result.utcoffset() is not None:
        raise ValueError(f"Expected a legacy local timestamp at {location}")
    if isinstance(value, str) and not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?",
        value,
    ):
        raise ValueError(f"Invalid timestamp at {location}")
    if not tz.datetime_exists(result, zone):
        raise ValueError(f"Nonexistent local timestamp at {location}")
    if tz.datetime_ambiguous(result, zone):
        raise ValueError(f"Ambiguous local timestamp at {location}")
    return result.replace(tzinfo=zone).astimezone(timezone.utc)


def current_revision(connection) -> str | None:
    """Read the Alembic marker without creating it."""
    return MigrationContext.configure(connection).get_current_revision()


def preflight(connection, zone: tzinfo) -> dict:
    """Validate the complete conversion before changing any rows or schema."""
    inspector = inspect(connection)
    for table in ("users", "audit"):
        if not inspector.has_table(table):
            raise ValueError(f"Missing database table: {table}")
    revision = current_revision(connection)
    if revision == UTC_REVISION:
        return {}
    if revision is not None:
        raise ValueError("Unsupported database revision")
    converted = {}
    for table in ("users", "audit"):
        columns = {column["name"]: column for column in inspector.get_columns(table)}
        if not {"id", "created", "updated"} <= columns.keys():
            raise ValueError(f"Missing timestamp columns in {table}")
        if any(
            not isinstance(columns[field]["type"], String)
            for field in ("created", "updated")
        ):
            raise ValueError(f"Expected legacy text timestamp columns in {table}")
        converted[table] = [
            {
                "id": row.id,
                **{
                    field: legacy_to_utc(
                        getattr(row, field), zone, f"{table}.{field} id={row.id}"
                    )
                    for field in ("created", "updated")
                },
            }
            for row in connection.execute(
                text(f"SELECT id, created, updated FROM {table}")
            )
        ]
    if connection.dialect.name == "sqlite":
        # Reflection does not preserve SQLite column collations or generated columns.
        for table in converted:
            if any(
                not constraint["name"]
                for constraint in inspector.get_check_constraints(table)
            ):
                raise ValueError(
                    f"Unnamed CHECK constraints in {table} require a reviewed migration"
                )
            ddl = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                {"name": table},
            ).scalar_one()
            if re.search(r"\b(COLLATE|GENERATED|REFERENCES)\b", ddl, re.I):
                raise ValueError(f"Custom {table} schema requires a reviewed migration")
        if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Database has invalid foreign keys")
    elif connection.dialect.name == "mssql":
        # Unknown triggers can rewrite timestamps or alter other records during conversion.
        if connection.execute(
            text(
                "SELECT COUNT(*) FROM sys.triggers WHERE parent_id IN "
                "(OBJECT_ID('users'), OBJECT_ID('audit')) AND is_disabled=0"
            )
        ).scalar_one():
            raise ValueError("Custom MSSQL triggers require a reviewed migration")
    else:
        raise ValueError("Unsupported database backend")
    return converted


def alembic_config(connection, **attributes) -> Config:
    """Keep credentials in memory, outside Alembic configuration files."""
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "migrations")
    )
    config.attributes.update(connection=connection, **attributes)
    return config


def backup_sqlite_database(connection) -> Path:
    """Create and check a consistent backup while the caller holds the write lock."""
    filename = next(
        row[2]
        for row in connection.exec_driver_sql("PRAGMA database_list")
        if row[1] == "main"
    )
    if not filename:
        raise ValueError("SQLite migration requires a file database for backup")
    source = Path(filename).resolve()
    directory = Path(os.environ.get("MTW_SQLITE_BACKUP_DIR") or source.parent)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    with tempfile.NamedTemporaryFile(
        prefix=f"{source.name}.pre-utc-{stamp}-",
        suffix=".bak",
        dir=directory,
        delete=False,
    ) as stream:
        backup = Path(stream.name)
    try:
        # A separate reader can back up committed pages while BEGIN IMMEDIATE
        # prevents other writers. The backup API also includes WAL contents.
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
            with closing(sqlite3.connect(backup)) as target:
                reader.backup(target)
                if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("SQLite backup integrity check failed")
        if hasattr(os, "chown") and os.geteuid() == 0:
            owner = source.stat()
            os.chown(backup, owner.st_uid, owner.st_gid)
    except Exception:
        backup.unlink()
        raise
    logger.info("SQLite backup created and integrity checked: %s", backup)
    return backup


def upgrade_database(engine, timezone_name: str = "", check: bool = False) -> dict:
    """Preflight or transactionally upgrade an existing database explicitly."""
    with engine.connect() as connection:
        try:
            if connection.dialect.name == "sqlite" and not check:
                # Begin real SQLite DDL transaction before Alembic creates its marker.
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            scripts = ScriptDirectory.from_config(alembic_config(connection))
            head = scripts.get_current_head()
            revision = current_revision(connection)
            if revision == head:
                connection.rollback()
                return {}
            if revision is not None:
                try:
                    pending = list(scripts.iterate_revisions(head, revision))
                except Exception:
                    raise ValueError("Unsupported database revision") from None
                if not pending:
                    raise ValueError(
                        "Database revision is not an ancestor of the current revision"
                    )
                converted = {}
                counts = {"revisions": len(pending)}
            else:
                converted = preflight(connection, source_timezone(timezone_name))
                counts = {table: len(rows) for table, rows in converted.items()}
            if not check:
                if connection.dialect.name == "sqlite":
                    backup_sqlite_database(connection)
                command.upgrade(alembic_config(connection, converted=converted), "head")
                connection.commit()
            else:
                connection.rollback()
            return counts
        except Exception:
            connection.rollback()
            raise


def vacuum_sqlite_database(engine) -> None:
    """Compact a committed UTC SQLite database outside a transaction."""
    if engine.dialect.name != "sqlite":
        raise ValueError("VACUUM is supported only for SQLite")
    with engine.connect() as connection:
        if current_revision(connection) != latest_revision():
            raise ValueError("VACUUM requires the current database revision")
        connection.rollback()
        logger.info("Starting SQLite VACUUM")
        connection.execution_options(isolation_level="AUTOCOMMIT").exec_driver_sql(
            "VACUUM"
        )
    logger.info("SQLite VACUUM completed")


def stamp_new_database(connection) -> None:
    """Mark a newly initialized UTC schema without converting its data."""
    command.stamp(alembic_config(connection), "head")


def latest_revision() -> str:
    """Discover the single supported Alembic head for startup validation."""
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "migrations")
    )
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise ValueError("No database migration head is available")
    return head


UTC_SERVER_DEFAULT = text("TODATETIMEOFFSET(SYSUTCDATETIME(), '+00:00')")
UTC_SQLITE_DEFAULT = text("(strftime('%Y-%m-%d %H:%M:%f','now') || '000')")
