"""Database engine setup and explicit initialization. Startup never applies DDL."""

from pathlib import Path
import re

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


class DatabaseValidationError(ValueError):
    """A database startup failure with a credential-safe operator message."""


class UTCMigrationRequired(DatabaseValidationError):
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
            raise DatabaseValidationError(
                "Configured MSSQL ODBC driver is not installed. Check MSSQL_DRIVER "
                "in instance/conf/cred/mtw.secrets.ini and install the matching "
                "ODBC driver for the application process architecture."
            )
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


def _validation_error(error: SQLAlchemyError) -> DatabaseValidationError:
    """Classify driver diagnostics without including driver text or parameters."""
    backend = current_app.config.get("DATABASE_TYPE", "sqlite")
    if backend == "mssql":
        original = getattr(error, "orig", None)
        args = getattr(original, "args", ())
        state = args[0] if args and isinstance(args[0], str) else ""
        # Inspect raw diagnostics only for classification. Never return their text.
        diagnostic = " ".join(str(arg) for arg in args[1:]).lower()
        native = set(re.findall(r"\((18456|4060|916|229)\)", diagnostic))
        if "certificate" in diagnostic or "ssl provider" in diagnostic:
            reason = (
                "TLS certificate validation or negotiation failed. Check the server "
                "certificate, its hostname and trust chain, and MSSQL_ENCRYPT."
            )
        elif native & {"4060", "916"}:
            reason = (
                "The selected database cannot be opened. Check MSSQL_DB in the main "
                "INI file, confirm that the database exists, and check login access."
            )
        elif state == "28000" or "18456" in native:
            reason = (
                "Authentication failed. Check MSSQL_USR and MSSQL_PWD, SQL Server "
                "authentication settings, and whether the login is enabled."
            )
        elif state == "42501" or "229" in native:
            reason = (
                "Database permission was denied. Check the login's database mapping "
                "and permissions to read the application tables and schema metadata."
            )
        elif state in {"08001", "08S01", "08004", "HYT00", "HYT01"}:
            reason = (
                "The connection failed or timed out. Check MSSQL_HOST, MSSQL_PORT, "
                "SQL Server TCP/IP and service status, firewall access, and TLS settings."
            )
        else:
            reason = (
                "Check MSSQL_DB in the main INI file. Check MSSQL_HOST, MSSQL_PORT, "
                "MSSQL_DRIVER, MSSQL_ENCRYPT, MSSQL_LONGASMAX, MSSQL_USR, and MSSQL_PWD "
                "in instance/conf/cred/mtw.secrets.ini. Check database access and "
                "schema metadata permissions."
            )
        safe_state = (
            f" (SQLSTATE {state})"
            if state
            in {"28000", "42501", "08001", "08S01", "08004", "HYT00", "HYT01", "42000"}
            else ""
        )
        return DatabaseValidationError(
            f"Cannot validate the MSSQL database{safe_state}. {reason} "
            "Connection settings belong in the private [mssql] section; "
            "MSSQL_DB belongs in the main [appconf] section. "
            "Raw driver details are omitted to protect credentials."
        )
    if backend == "postgres":
        checks = (
            "Check POSTGRES_DB in the main INI file and the [postgres] connection "
            "settings in instance/conf/cred/mtw.secrets.ini. Check server availability, "
            "TLS settings, authentication, and schema permissions."
        )
    else:
        checks = (
            "Check SQLITE_DB in the main INI file, the database file in instance/db/, "
            "file permissions, available disk space, and database integrity."
        )
    return DatabaseValidationError(
        f"Cannot validate the configured database connection. {checks} "
        "Raw driver details are omitted to protect credentials."
    )


def validate_database(require_utc: bool = True) -> None:
    """Check required columns without changing the existing schema."""
    try:
        inspector = inspect(db.engine)
        for model in (User, Audit):
            table = model.__table__
            if not inspector.has_table(table.name):
                raise DatabaseValidationError(
                    f"Missing database table: {table.name}. Check the selected database "
                    "and schema. For a new empty database, run init-database first. "
                    "Changing DATABASE_TYPE does not transfer existing data."
                )
            columns = {column["name"] for column in inspector.get_columns(table.name)}
            missing = set(table.columns.keys()) - columns
            if missing:
                raise DatabaseValidationError(
                    f"Missing columns in {table.name}: {', '.join(sorted(missing))}"
                )
        if require_utc:
            with db.engine.connect() as connection:
                if current_revision(connection) != UTC_REVISION:
                    raise UTCMigrationRequired(
                        "Database requires UTC migration. Run migrate-database first."
                    )
    except SQLAlchemyError as error:
        raise _validation_error(error) from None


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
