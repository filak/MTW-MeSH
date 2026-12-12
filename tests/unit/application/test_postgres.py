"""PostgreSQL schema and UTC contracts without a live database."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import insert
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from application.modules import database as mdb
from application.modules.database_setup import database_url
from application.modules.models import Audit, User
from application.modules.utc_datetime import UTCDateTime


def test_postgres_url_preserves_literal_credentials_and_database():
    url = database_url(
        dict(
            DATABASE_TYPE="postgres",
            SQLITE_DB="ignored",
            MSSQL_DB="ignored",
            POSTGRES_DB="translation_fr",
            POSTGRES_HOST="localhost",
            POSTGRES_PORT=5433,
            POSTGRES_USR="user@name",
            POSTGRES_PWD="literal%:@/password",
            POSTGRES_SSLMODE="verify-full",
        )
    )
    assert url.drivername == "postgresql+psycopg"
    assert url.database == "translation_fr"
    assert url.username == "user@name"
    assert url.password == "literal%:@/password"
    assert url.port == 5433
    assert url.query == {"sslmode": "verify-full"}


def test_postgres_schema_has_generated_ids_unicode_text_and_aware_defaults():
    dialect = postgresql.dialect()
    for model in (User, Audit):
        ddl = str(CreateTable(model.__table__).compile(dialect=dialect))
        assert "SERIAL NOT NULL" in ddl
        assert "TEXT" in ddl
        assert (
            ddl.count("TIMESTAMP WITH TIME ZONE DEFAULT statement_timestamp() NOT NULL")
            == 2
        )
        assert "FOREIGN KEY" not in ddl
    index = next(iter(User.__table__.indexes))
    ddl = str(CreateIndex(index).compile(dialect=dialect))
    assert "CREATE UNIQUE INDEX i_users_username ON users (username)" == ddl
    assert User.__table__.c.username.nullable
    statement = insert(Audit).values(
        userid=0, username="Žluťoučký", targetyear=2026, event="test", otype="concept"
    )
    assert "RETURNING audit.id" in str(statement.compile(dialect=dialect))


def test_postgres_utc_type_normalizes_offsets_and_rejects_naive_values():
    field = UTCDateTime()
    dialect = postgresql.dialect()
    value = datetime(2026, 3, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    assert str(field.compile(dialect=dialect)) == "TIMESTAMP WITH TIME ZONE"
    assert field.process_bind_param(value, dialect) == datetime(
        2026, 2, 28, 22, 30, tzinfo=timezone.utc
    )
    assert field.process_result_value(value, dialect).tzinfo == timezone.utc
    with pytest.raises(ValueError, match="timezone-aware"):
        field.process_bind_param(value.replace(tzinfo=None), dialect)


def test_postgres_report_month_explicitly_uses_utc(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        mdb, "db", SimpleNamespace(engine=SimpleNamespace(dialect=postgresql.dialect()))
    )
    expression = mdb._month(Audit.created)
    sql = str(
        expression.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert sql == "to_char(timezone('UTC', audit.created), 'YYYY-MM')"
