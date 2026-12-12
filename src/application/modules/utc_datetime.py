"""UTC datetime values for SQLite, SQL Server, and PostgreSQL."""

from datetime import datetime, timezone

from sqlalchemy import DateTime
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class utc_default(FunctionElement):
    """Database-side UTC default for inserts outside SQLAlchemy."""

    type = DateTime(timezone=True)
    inherit_cache = True


@compiles(utc_default, "sqlite")
def sqlite_utc_default(element, compiler, **kwargs) -> str:
    return "(strftime('%Y-%m-%d %H:%M:%f','now') || '000')"


@compiles(utc_default, "mssql")
def mssql_utc_default(element, compiler, **kwargs) -> str:
    return "TODATETIMEOFFSET(SYSUTCDATETIME(), '+00:00')"


@compiles(utc_default, "postgresql")
def postgres_utc_default(element, compiler, **kwargs) -> str:
    return "statement_timestamp()"


class UTCDateTime(TypeDecorator):
    """Store UTC and restore timezone information discarded by SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError("UTCDateTime requires a timezone-aware datetime")
        value = value.astimezone(timezone.utc)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def format_utc(value: datetime | None) -> str:
    """Format a database timestamp for display with an explicit UTC label."""
    if value is None:
        return ""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("UTC display requires a timezone-aware datetime")
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
