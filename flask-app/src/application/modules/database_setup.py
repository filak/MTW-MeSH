"""Database engine setup and explicit initialization. Startup never applies DDL."""

from pathlib import Path

from flask import Flask, current_app
from sqlalchemy import URL, inspect
from sqlalchemy.exc import SQLAlchemyError

from application.modules.extensions import db
from application.modules.models import Audit, User
from application.modules.database_migrations import (
    UTC_REVISION,
    current_revision,
    stamp_new_database,
)


class UTCMigrationRequired(ValueError):
    """The configured database needs the explicit UTC migration."""


def database_url(config: dict) -> URL:
    """Build a connection URL without interpolating credentials."""
    backend = config.get("DATABASE_TYPE", "sqlite")
    if backend == "sqlite":
        return URL.create("sqlite", database=str(Path(config["DATABASE"]).resolve()))
    if backend == "postgres":
        return URL.create(
            "postgresql+psycopg",
            username=config["POSTGRES_USR"],
            password=config["POSTGRES_PWD"],
            host=config["POSTGRES_HOST"],
            port=config["POSTGRES_PORT"],
            database=config["POSTGRES_DB"],
            query={"sslmode": config["POSTGRES_SSLMODE"]},
        )
    if backend != "mssql":
        raise ValueError("DATABASE_TYPE must be sqlite, mssql, or postgres")
    return URL.create(
        "mssql+pyodbc",
        username=config["MSSQL_USR"],
        password=config["MSSQL_PWD"],
        host=config["MSSQL_HOST"],
        port=config["MSSQL_PORT"],
        database=config["MSSQL_DB"],
        query={
            "driver": config["MSSQL_DRIVER"],
            "Encrypt": config["MSSQL_ENCRYPT"],
            "LongAsMax": config["MSSQL_LONGASMAX"],
        },
    )


def configure_database(
    app: Flask, initialize: bool = False, migration: bool = False
) -> None:
    """Register an engine. Require an existing database during normal startup."""
    url = database_url(app.config)
    if url.drivername == "sqlite" and not initialize:
        path = Path(app.config["DATABASE"])
        if not path.is_file():
            raise ValueError("SQLite database does not exist. Run init-database first.")
        # SQLite must not create a replacement if the file disappears after validation.
        url = URL.create(
            "sqlite",
            database="file:" + path.resolve().as_posix(),
            query={"mode": "rw", "uri": "true"},
        )
    if url.drivername == "mssql+pyodbc":
        import pyodbc

        if app.config["MSSQL_DRIVER"] not in pyodbc.drivers():
            raise ValueError("Configured MSSQL ODBC driver is not installed")
    app.config.update(
        SQLALCHEMY_DATABASE_URI=url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ECHO=False,
        SQLALCHEMY_ENGINE_OPTIONS={"hide_parameters": True, "pool_pre_ping": True},
    )
    db.init_app(app)
    if not initialize:
        with app.app_context():
            validate_database(require_utc=not migration)


def validate_database(require_utc: bool = True) -> None:
    """Check required columns without changing the existing schema."""
    try:
        inspector = inspect(db.engine)
        for model in (User, Audit):
            table = model.__table__
            if not inspector.has_table(table.name):
                raise ValueError(f"Missing database table: {table.name}")
            columns = {column["name"] for column in inspector.get_columns(table.name)}
            missing = set(table.columns.keys()) - columns
            if missing:
                raise ValueError(
                    f"Missing columns in {table.name}: {', '.join(sorted(missing))}"
                )
        if require_utc:
            with db.engine.connect() as connection:
                if current_revision(connection) != UTC_REVISION:
                    raise UTCMigrationRequired(
                        "Database requires UTC migration. Run migrate-database first."
                    )
    except SQLAlchemyError:
        raise ValueError("Cannot validate the configured database connection") from None


def initialize_database() -> None:
    """Create a new schema only. Refuse databases that already contain tables."""
    if inspect(db.engine).get_table_names():
        raise ValueError("Database already contains tables. Initialization refused.")
    if db.engine.dialect.name == "sqlite":
        # Use the UTC schema, including views, indexes, and raw-SQL update triggers.
        from shared.utils import get_instance_dir

        schema = Path(get_instance_dir(current_app, "db/mtw_schema.sql"))
        connection = db.engine.raw_connection()
        try:
            connection.executescript(schema.read_text(encoding="utf-8"))
            connection.commit()
        finally:
            connection.close()
        with db.engine.begin() as connection:
            stamp_new_database(connection)
    else:
        # Create server schemas and their revision in one transaction.
        with db.engine.begin() as connection:
            db.metadata.create_all(bind=connection)
            # Bounded keys also satisfy SQL Server index-size limits.
            for name, columns in (
                ("i_audit_year_state", "targetyear, tstate, otype"),
                ("i_audit_apid", "apid"),
                ("i_audit_dui", "dui"),
                ("i_audit_user", "userid, targetyear"),
            ):
                connection.exec_driver_sql(f"CREATE INDEX {name} ON audit ({columns})")
            stamp_new_database(connection)
    validate_database()
