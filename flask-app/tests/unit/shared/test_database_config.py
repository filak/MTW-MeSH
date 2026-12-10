"""Configuration regressions without reading live credentials or connecting."""

import configparser
import sys

import pytest
from flask import Flask

from shared.database_config import database_settings, load_private_settings


def _config(text=""):
    conf = configparser.ConfigParser()
    conf.read_string("[appconf]\n" + text)
    return conf


@pytest.mark.parametrize(
    "settings,name",
    [
        ("", "mtw"),
        ("SQLITE_DB=local", "local"),
        ("DATABASE_NAME=legacy.db", "legacy"),
        ("SQLITE_DB=local.db", "local"),
        ("SQLITE_DB=local\nDATABASE_NAME=local.db", "local"),
    ],
)
def test_sqlite_names_preserve_instance_location(tmp_path, settings, name):
    app = Flask(__name__, instance_path=str(tmp_path))
    with app.app_context():
        values = database_settings(_config(settings))
    assert values["DATABASE_TYPE"] == "sqlite"
    assert values["SQLITE_DB"] == name
    assert values["DATABASE"] == str(tmp_path / "db" / (name + ".db"))


@pytest.mark.parametrize(
    "settings",
    [
        "DATABASE_TYPE=other",
        "SQLITE_DB=one\nDATABASE_NAME=two",
        "SQLITE_DB=../outside",
        "SQLITE_DB=C:\\outside",
    ],
)
def test_invalid_backend_or_filename_is_rejected(settings):
    with Flask(__name__).app_context(), pytest.raises(ValueError):
        database_settings(_config(settings))


@pytest.mark.parametrize("name", ["server_database", "translation_fr"])
def test_mssql_database_is_selected_by_main_config(tmp_path, name):
    _secrets(tmp_path, "[mssql]\nMSSQL_DB=ignored\nMSSQL_USR=test\nMSSQL_PWD=test\n")
    app = Flask(__name__, instance_path=str(tmp_path))
    with app.app_context():
        values = database_settings(
            _config(
                "DATABASE_TYPE=mssql\nSQLITE_DB=local\nDATABASE_NAME=older\n"
                f"MSSQL_DB={name}\nMSSQL_HOST=ignored"
            )
        )
        assert values == {"DATABASE_TYPE": "mssql", "MSSQL_DB": name, "TIMEZONE": ""}
        app.config.update(values)
        private_values = load_private_settings()
        assert "MSSQL_DB" not in private_values
        app.config.update(private_values)
    assert app.config["MSSQL_DB"] == name


def test_main_mssql_database_default():
    with Flask(__name__).app_context():
        assert database_settings(_config("DATABASE_TYPE=mssql"))["MSSQL_DB"] == "mtw"


@pytest.mark.parametrize("name", [None, "translation_fr"])
def test_postgres_database_is_selected_only_by_main_config(tmp_path, name):
    _secrets(
        tmp_path,
        "[postgres]\nPOSTGRES_DB=ignored\nPOSTGRES_USR=test\nPOSTGRES_PWD=test\n",
    )
    app = Flask(__name__, instance_path=str(tmp_path))
    settings = "DATABASE_TYPE=postgres\nPOSTGRES_HOST=ignored\n"
    if name is not None:
        settings += f"POSTGRES_DB={name}\n"
    with app.app_context():
        values = database_settings(_config(settings))
        assert values == {
            "DATABASE_TYPE": "postgres",
            "POSTGRES_DB": name or "mtw",
            "TIMEZONE": "",
        }
        app.config.update(values)
        private_values = load_private_settings()
    assert "POSTGRES_DB" not in private_values
    assert private_values["POSTGRES_HOST"] == "127.0.0.1"
    assert private_values["POSTGRES_PORT"] == 5432
    assert private_values["POSTGRES_SSLMODE"] == "prefer"


def test_postgres_private_values_are_literal_and_process_specific(tmp_path):
    _secrets(
        tmp_path,
        "[postgres]\nPOSTGRES_HOST=db.example\nPOSTGRES_PORT=5433\n"
        "POSTGRES_SSLMODE=verify-full\nPOSTGRES_USR=user@name\n"
        "POSTGRES_PWD=100%literal:@\n",
    )
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config["DATABASE_TYPE"] = "postgres"
    with app.app_context():
        assert load_private_settings() == {
            "API_AUTH_BASIC": None,
            "POSTGRES_HOST": "db.example",
            "POSTGRES_PORT": 5433,
            "POSTGRES_SSLMODE": "verify-full",
            "POSTGRES_USR": "user@name",
            "POSTGRES_PWD": "100%literal:@",
        }
        assert load_private_settings(worker_only=True) == {"API_AUTH_BASIC": None}
        app.config["DATABASE_TYPE"] = "sqlite"
        assert load_private_settings() == {"API_AUTH_BASIC": None}


@pytest.mark.parametrize(
    "settings,error",
    [
        ("", "Missing POSTGRES_USR"),
        ("POSTGRES_USR=test\n", "Missing POSTGRES_PWD"),
        ("POSTGRES_PORT=invalid\n", "invalid literal"),
        ("POSTGRES_PORT=0\n", "POSTGRES_PORT"),
        ("POSTGRES_PORT=65536\n", "POSTGRES_PORT"),
        ("POSTGRES_SSLMODE=invalid\n", "POSTGRES_SSLMODE"),
    ],
)
def test_invalid_postgres_settings_are_ignored_by_other_processes(
    tmp_path, settings, error
):
    _secrets(tmp_path, "[postgres]\n" + settings)
    app = Flask(__name__, instance_path=str(tmp_path))
    with app.app_context():
        assert load_private_settings() == {"API_AUTH_BASIC": None}
        app.config["DATABASE_TYPE"] = "postgres"
        assert load_private_settings(worker_only=True) == {"API_AUTH_BASIC": None}
        with pytest.raises(ValueError, match=error):
            load_private_settings()


def _secrets(tmp_path, content):
    path = tmp_path / "conf/cred/mtw.secrets.ini"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_private_values_are_literal_and_process_specific(tmp_path):
    _secrets(
        tmp_path,
        "[mssql]\nMSSQL_DB=server_database\nMSSQL_HOST=db.example\n"
        "MSSQL_PORT=1444\nMSSQL_DRIVER=custom-driver\nMSSQL_ENCRYPT=no\n"
        "MSSQL_LONGASMAX=no\nMSSQL_USR=sql-user\nMSSQL_PWD=100%literal:@\n"
        "[worker]\nAPI_AUTH_BASIC_USER=worker\nAPI_AUTH_BASIC_PWD=a:b%password\n",
    )
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config["DATABASE_TYPE"] = "mssql"
    with app.app_context():
        values = load_private_settings()
        worker_values = load_private_settings(worker_only=True)
    assert values == {
        "MSSQL_HOST": "db.example",
        "MSSQL_PORT": 1444,
        "MSSQL_DRIVER": "custom-driver",
        "MSSQL_ENCRYPT": "no",
        "MSSQL_LONGASMAX": "no",
        "MSSQL_USR": "sql-user",
        "MSSQL_PWD": "100%literal:@",
        "API_AUTH_BASIC": ("worker", "a:b%password"),
    }
    assert worker_values == {"API_AUTH_BASIC": ("worker", "a:b%password")}
    app.config["DATABASE_TYPE"] = "sqlite"
    with app.app_context():
        assert load_private_settings() == worker_values


def test_private_mssql_defaults(tmp_path):
    _secrets(tmp_path, "[mssql]\nMSSQL_USR=test\nMSSQL_PWD=test\n")
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config["DATABASE_TYPE"] = "mssql"
    with app.app_context():
        values = load_private_settings()
    assert "MSSQL_DB" not in values
    assert values["MSSQL_HOST"] == "127.0.0.1"
    assert values["MSSQL_PORT"] == 1433
    assert values["MSSQL_DRIVER"] == "ODBC Driver 18 for SQL Server"
    assert values["MSSQL_ENCRYPT"] == "yes"
    assert values["MSSQL_LONGASMAX"] == "yes"


def test_old_private_appconf_credentials_are_not_loaded(tmp_path):
    _secrets(tmp_path, "[appconf]\nMSSQL_USR=old\nMSSQL_PWD=old\n")
    app = Flask(__name__, instance_path=str(tmp_path))
    app.config["DATABASE_TYPE"] = "mssql"
    with app.app_context(), pytest.raises(ValueError, match=r"\[mssql\]"):
        load_private_settings()


def test_worker_and_sqlite_ignore_invalid_mssql_port(tmp_path):
    _secrets(tmp_path, "[mssql]\nMSSQL_PORT=invalid\n")
    app = Flask(__name__, instance_path=str(tmp_path))
    with app.app_context():
        assert load_private_settings() == {"API_AUTH_BASIC": None}
        app.config["DATABASE_TYPE"] = "mssql"
        assert load_private_settings(worker_only=True) == {"API_AUTH_BASIC": None}
        with pytest.raises(ValueError):
            load_private_settings()


def test_missing_optional_secrets_and_required_sql_credentials(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path))
    with app.app_context():
        assert load_private_settings() == {"API_AUTH_BASIC": None}
        app.config["DATABASE_TYPE"] = "mssql"
        assert load_private_settings(worker_only=True) == {"API_AUTH_BASIC": None}
        with pytest.raises(ValueError, match="Missing MSSQL_USR"):
            load_private_settings()


def test_incomplete_or_malformed_secrets_do_not_disclose_values(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path))
    _secrets(tmp_path, "[worker]\nAPI_AUTH_BASIC_USER=private-value\n")
    with app.app_context(), pytest.raises(ValueError, match="both credentials"):
        load_private_settings()
    _secrets(tmp_path, "[worker]\nAPI_AUTH_BASIC_USER=private-value\nprivate-value\n")
    with app.app_context(), pytest.raises(ValueError) as error:
        load_private_settings()
    assert "private-value" not in str(error.value)


def test_frozen_configuration_and_secrets_use_executable_directory(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "mtw.exe"))
    _secrets(
        tmp_path / "instance",
        "[worker]\nAPI_AUTH_BASIC_USER=test\nAPI_AUTH_BASIC_PWD=literal%pwd\n",
    )
    with Flask(__name__).app_context():
        assert database_settings(_config())["DATABASE"] == str(
            tmp_path / "instance/db/mtw.db"
        )
        assert load_private_settings()["API_AUTH_BASIC"] == ("test", "literal%pwd")
