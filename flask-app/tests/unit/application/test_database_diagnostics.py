"""Credential-safe startup diagnostics without live database connections."""

from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from application.modules import database_setup as setup


@pytest.mark.parametrize(
    "state,detail,expected",
    [
        ("28000", "Login failed (18456)", "Authentication failed"),
        ("42000", "Cannot open database (4060)", "database cannot be opened"),
        ("08004", "Cannot access database (916)", "database cannot be opened"),
        ("42000", "SELECT permission denied (229)", "permission was denied"),
        ("42501", "Permission denied", "permission was denied"),
        ("08001", "SSL Provider: certificate chain untrusted", "TLS certificate"),
        ("08001", "Connection refused", "connection failed or timed out"),
        ("08S01", "Communication link failure", "connection failed or timed out"),
        ("HYT00", "Login timeout expired", "connection failed or timed out"),
        ("HYT01", "Connection timeout", "connection failed or timed out"),
        ("42000", "Unknown SQL failure", "schema metadata permissions"),
        ("SECRET-STATE", "Unknown SQL failure", "schema metadata permissions"),
    ],
)
@pytest.mark.parametrize("phase", ["connect", "columns"])
def test_mssql_validation_classifies_failure_without_exposing_credentials(
    monkeypatch, state, detail, expected, phase
):
    app = Flask(__name__)
    app.config["DATABASE_TYPE"] = "mssql"
    failure = OperationalError(
        "SELECT secret-statement",
        {"password": "secret-parameter"},
        Exception(state, detail + " UID=secret-user;PWD=secret-password"),
    )

    def fail(*args):
        raise failure

    inspector = SimpleNamespace(has_table=lambda name: True, get_columns=fail)
    monkeypatch.setattr(setup, "db", SimpleNamespace(engine=object()))
    monkeypatch.setattr(
        setup, "inspect", fail if phase == "connect" else lambda engine: inspector
    )
    with app.app_context(), pytest.raises(setup.DatabaseValidationError) as caught:
        setup.validate_database()
    message = str(caught.value)
    assert expected in message
    assert "MSSQL_DB" in message
    assert "private [mssql]" in message
    for sensitive in (
        "secret-user",
        "secret-password",
        "secret-statement",
        "secret-parameter",
    ):
        assert sensitive not in message
    assert "SECRET-STATE" not in message
    if state != "SECRET-STATE":
        assert f"SQLSTATE {state}" in message
    assert caught.value.__suppress_context__


@pytest.mark.parametrize(
    "backend,expected", [("postgres", "POSTGRES_DB"), ("sqlite", "SQLITE_DB")]
)
def test_non_mssql_validation_has_backend_checks(monkeypatch, backend, expected):
    app = Flask(__name__)
    app.config["DATABASE_TYPE"] = backend

    def fail(engine):
        raise SQLAlchemyError("secret-driver-details")

    monkeypatch.setattr(setup, "db", SimpleNamespace(engine=object()))
    monkeypatch.setattr(setup, "inspect", fail)
    with app.app_context(), pytest.raises(setup.DatabaseValidationError) as caught:
        setup.validate_database()
    assert expected in str(caught.value)
    assert "secret-driver-details" not in str(caught.value)


def test_missing_mssql_driver_explains_configuration(monkeypatch):
    import pyodbc

    app = Flask(__name__)
    app.config.update(
        DATABASE_TYPE="mssql",
        MSSQL_DRIVER="missing-driver",
        MSSQL_HOST="localhost",
        MSSQL_PORT=1433,
        MSSQL_DB="test",
        MSSQL_USR="secret-user",
        MSSQL_PWD="secret-password",
        MSSQL_ENCRYPT="yes",
        MSSQL_LONGASMAX="yes",
    )
    monkeypatch.setattr(pyodbc, "drivers", lambda: [])
    with pytest.raises(setup.DatabaseValidationError) as caught:
        setup.configure_database(app)
    assert "MSSQL_DRIVER" in str(caught.value)
    assert "architecture" in str(caught.value)
    assert "secret-user" not in str(caught.value)
    assert "secret-password" not in str(caught.value)
