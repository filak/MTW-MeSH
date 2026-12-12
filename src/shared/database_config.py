"""INI database settings and private credentials. No web application imports."""

import configparser
from pathlib import Path

from flask import current_app

from shared.utils import get_instance_dir


def database_settings(conf: configparser.ConfigParser) -> dict:
    """Resolve independent database names without opening either backend."""
    section = "appconf"
    backend = conf.get(section, "DATABASE_TYPE", fallback="sqlite").strip().lower()
    if backend not in {"sqlite", "mssql", "postgres"}:
        raise ValueError("DATABASE_TYPE must be sqlite, mssql, or postgres")
    values = {
        "DATABASE_TYPE": backend,
        "TIMEZONE": conf.get(section, "TIMEZONE", fallback="").strip(),
    }
    if backend == "sqlite":
        name = conf.get(section, "SQLITE_DB", fallback=None)
        legacy = conf.get(section, "DATABASE_NAME", fallback=None)

        def normalize(value):
            return value.removesuffix(".db") + ".db"

        if name and legacy and normalize(name) != normalize(legacy):
            raise ValueError("SQLITE_DB and DATABASE_NAME select different files")
        name = normalize(name or legacy or "mtw")
        if Path(name).name != name or "/" in name or "\\" in name:
            raise ValueError("SQLITE_DB must be a filename")
        values.update(
            SQLITE_DB=name.removesuffix(".db"),
            DATABASE_NAME=name,
            DATABASE=get_instance_dir(current_app, "db/" + name),
        )
    elif backend == "mssql":
        values["MSSQL_DB"] = conf.get(section, "MSSQL_DB", fallback="mtw")
    else:
        values["POSTGRES_DB"] = conf.get(section, "POSTGRES_DB", fallback="mtw")
    return values


def load_private_settings(worker_only: bool = False) -> dict:
    """Load private connection settings and optional worker credentials literally."""
    path = Path(get_instance_dir(current_app, "conf/cred/mtw.secrets.ini"))
    conf = configparser.ConfigParser(interpolation=None)
    if path.exists():
        try:
            with path.open(encoding="utf-8-sig") as stream:
                conf.read_file(stream)
        except (OSError, configparser.Error):
            raise ValueError("Cannot read mtw.secrets.ini") from None

    values = {"API_AUTH_BASIC": None}
    user = conf.get("worker", "API_AUTH_BASIC_USER", fallback="")
    password = conf.get("worker", "API_AUTH_BASIC_PWD", fallback="")
    if bool(user) != bool(password):
        raise ValueError("Worker basic authentication requires both credentials")
    if user and password:
        values["API_AUTH_BASIC"] = (user, password)
    if not worker_only and current_app.config.get("DATABASE_TYPE") == "mssql":
        for key, default in (
            ("MSSQL_HOST", "127.0.0.1"),
            ("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server"),
            ("MSSQL_ENCRYPT", "yes"),
            ("MSSQL_LONGASMAX", "yes"),
        ):
            values[key] = conf.get("mssql", key, fallback=default)
        values["MSSQL_PORT"] = conf.getint("mssql", "MSSQL_PORT", fallback=1433)
        for key in ("MSSQL_USR", "MSSQL_PWD"):
            value = conf.get("mssql", key, fallback="")
            if not value:
                raise ValueError(f"Missing {key} in mtw.secrets.ini [mssql]")
            values[key] = value
    if not worker_only and current_app.config.get("DATABASE_TYPE") == "postgres":
        values["POSTGRES_HOST"] = conf.get(
            "postgres", "POSTGRES_HOST", fallback="127.0.0.1"
        )
        values["POSTGRES_PORT"] = conf.getint(
            "postgres", "POSTGRES_PORT", fallback=5432
        )
        if not 1 <= values["POSTGRES_PORT"] <= 65535:
            raise ValueError("POSTGRES_PORT must be between 1 and 65535")
        values["POSTGRES_SSLMODE"] = (
            conf.get("postgres", "POSTGRES_SSLMODE", fallback="prefer").strip().lower()
        )
        if values["POSTGRES_SSLMODE"] not in {
            "disable",
            "allow",
            "prefer",
            "require",
            "verify-ca",
            "verify-full",
        }:
            raise ValueError("Invalid POSTGRES_SSLMODE")
        for key in ("POSTGRES_USR", "POSTGRES_PWD"):
            value = conf.get("postgres", key, fallback="")
            if not value:
                raise ValueError(f"Missing {key} in mtw.secrets.ini [postgres]")
            values[key] = value
    return values
