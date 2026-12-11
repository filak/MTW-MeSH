"""Initialize and run the complete local Docker installation."""

import argparse
import configparser
from contextlib import closing
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
from urllib.request import urlopen

INSTANCE = Path("/app/instance")
DEFAULTS = Path("/opt/default-instance")
LOG = logging.getLogger("mtw-mesh.install")


def copy_new(source: Path, target: Path) -> None:
    """Copy a regular file without replacing an existing destination."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as incoming, target.open("xb") as output:
        shutil.copyfileobj(incoming, output)
    target.chmod(0o600)


def sqlite_copy(source: Path, target: Path) -> None:
    """Create and verify an exclusive SQLite backup."""
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as original:
        if original.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite backup failed integrity_check")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch(exist_ok=False)
        try:
            with closing(sqlite3.connect(target)) as destination:
                original.backup(destination)
                if destination.execute("PRAGMA integrity_check").fetchall() != [
                    ("ok",)
                ]:
                    raise ValueError("SQLite restore failed integrity_check")
        except Exception:
            target.unlink()
            raise


def docker_config(config: configparser.ConfigParser) -> None:
    """Adapt a copied configuration to local Docker networking and SQLite."""
    for section in ("appconf", "worker", "sparqlconf"):
        if not config.has_section(section):
            config.add_section(section)
    config["appconf"].update(
        DATABASE_TYPE="sqlite",
        SQLITE_DB="mtw",
        CSRF_COOKIE_SECURE="False",
        SESSIONS='{"SESSION_COOKIE_NAME":"mtw_docker","SESSION_COOKIE_SECURE":false}',
        SRC_DIR="/input",
        EXP_DIR="/app/instance/_data/out",
    )
    config.remove_option("appconf", "DATABASE_NAME")
    config.remove_option("appconf", "SERVER_NAME")
    config["worker"]["WORKER_HOST"] = "http://worker:55933/"
    config["worker"]["API_STATUS"] = "private"
    config["sparqlconf"]["SPARQL_HOST"] = "http://fuseki:3030/"
    config["sparqlconf"]["SPARQL_DATASET"] = "mesh"


def load_config(path: Path) -> configparser.ConfigParser:
    """Read literal INI values, including percent signs."""
    config = configparser.ConfigParser(interpolation=None)
    with path.open(encoding="utf-8-sig") as stream:
        config.read_file(stream)
    return config


def write_config(config: configparser.ConfigParser, path: Path) -> None:
    """Replace a configuration file after writing it completely."""
    temporary = path.with_suffix(".pending")
    with temporary.open("x", encoding="utf-8") as stream:
        config.write(stream)
    temporary.replace(path)


def own_files() -> None:
    """Give the configured runtime user access to this installation's files."""
    if not hasattr(os, "chown") or os.geteuid() != 0:
        return
    uid, gid = int(os.getenv("MTW_UID", "1000")), int(os.getenv("MTW_GID", "1000"))
    # This command operates only on the dedicated instance mount and database volume.
    for path in [INSTANCE, *INSTANCE.rglob("*")]:
        if not path.is_symlink():
            os.chown(path, uid, gid)


def initialize() -> None:
    """Seed missing resources and initialize only a new SQLite database."""
    config_path = INSTANCE / "conf/mtw-docker.ini"
    new_config = not config_path.exists()
    for source in DEFAULTS.rglob("*"):
        if source.is_file():
            target = INSTANCE / source.relative_to(DEFAULTS)
            if not target.exists():
                copy_new(source, target)
    for directory in ("cache", "sessions", "temp", "logs", "_data/out", "conf/cred"):
        (INSTANCE / directory).mkdir(parents=True, exist_ok=True)
    if new_config:
        config = load_config(config_path)
        year = int(os.getenv("MTW_YEAR", "2026"))
        config["appconf"].update(
            TARGET_YEAR=str(year),
            PREV_YEAR_DEF=str(year - 1),
            PREV_YEARS=str(year - 1),
            REVISED_AFTER=f"{year}-01-01",
            CREATED_AFTER=f"{year}-01-01",
        )
        config["sparqlconf"].update(
            TARGET_LANG=os.getenv("MTW_TARGET_LANG", "cs"),
            TARGET_NS=os.getenv("MTW_TARGET_NS", "http://mesh.medvik.cz/link/"),
            SOURCE_NS=os.getenv("MTW_SOURCE_NS", "http://id.nlm.nih.gov/mesh/"),
        )
        write_config(config, config_path)
    config = load_config(config_path)
    if (
        config.get("appconf", "DATABASE_TYPE") != "sqlite"
        or config.get("appconf", "SQLITE_DB") != "mtw"
    ):
        raise ValueError(
            "Docker installation requires DATABASE_TYPE=sqlite and SQLITE_DB=mtw"
        )
    database = INSTANCE / "db/mtw.db"
    admin = INSTANCE / "conf/mtw-admin.tmp"
    if not new_config and not database.exists():
        raise ValueError(
            "Existing instance is missing SQLite. Restore its matching database; initialization refused"
        )
    if database.exists() and not admin.exists():
        raise ValueError(
            "Existing database requires its matching administrator configuration"
        )
    if not admin.exists():
        import bcrypt

        password = secrets.token_urlsafe(24)
        credential = INSTANCE / "conf/cred/docker-initial-admin-password.txt"
        with credential.open("x", encoding="utf-8") as stream:
            stream.write(password + "\n")
        credential.chmod(0o600)
        private = configparser.ConfigParser(interpolation=None)
        private["adminconf"] = {
            "ADMINNAME": os.getenv("MTW_ADMIN_LOGIN", "admin"),
            "ADMINPASS": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
            "SECRET_KEY": secrets.token_urlsafe(32),
        }
        private["worker"] = {"API_KEY": secrets.token_urlsafe(32)}
        with admin.open("x", encoding="utf-8") as stream:
            private.write(stream)
        admin.chmod(0o600)
        LOG.info(
            "Initial password saved in instance/conf/cred/docker-initial-admin-password.txt"
        )
    if not database.exists():
        subprocess.run(
            [sys.executable, "src/init-database.py", "--config", "conf/mtw-docker.ini"],
            check=True,
        )
    # Startup validation applies no migrations and must reject historical databases.
    from flask import Flask
    from application.modules.database_setup import configure_database
    from application.modules.extensions import db
    from shared.database_config import database_settings

    app = Flask(__name__, instance_path=str(INSTANCE))
    with app.app_context():
        app.config.update(database_settings(config))
        try:
            configure_database(app)
        finally:
            if "sqlalchemy" in app.extensions:
                db.session.remove()
                db.engine.dispose()
    rdf = Path("/rdf/ready.json")
    if rdf.is_file():
        signature = hashlib.sha256(rdf.read_bytes()).hexdigest()
        marker = INSTANCE / ".docker-rdf.sha256"
        if not marker.is_file() or marker.read_text(encoding="utf-8") != signature:
            clear_cache()
            marker.write_text(signature, encoding="utf-8")
    from application.version import SERVER_VERSION
    from worker.version import WORKER_VERSION

    (INSTANCE / ".docker-image.json").write_text(
        json.dumps(
            {
                "web": SERVER_VERSION,
                "worker": WORKER_VERSION,
            }
        ),
        encoding="utf-8",
    )
    own_files()
    if hasattr(os, "chown") and os.geteuid() == 0:
        uid, gid = int(os.getenv("MTW_UID", "1000")), int(os.getenv("MTW_GID", "1000"))
        for directory in (Path("/input"), Path("/backups")):
            if directory.is_dir():
                os.chown(directory, uid, gid)
    LOG.info(
        "SQLite and instance files are ready; existing configuration and keys retained"
    )


def restore(args: argparse.Namespace) -> None:
    """Restore a bundle or explicit legacy files into an unused installation."""
    if (INSTANCE / "db/mtw.db").exists() or (INSTANCE / "conf/mtw-docker.ini").exists():
        raise ValueError(
            "Restore requires a fresh instance directory and SQLite volume"
        )
    if args.bundle:
        bundle = args.bundle.resolve()
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("format") != 1:
            raise ValueError("Unsupported backup format")
        actual = {
            path.relative_to(bundle).as_posix()
            for path in bundle.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        if actual != set(manifest["files"]):
            raise ValueError("Backup file list does not match its manifest")
        for name, checksum in manifest["files"].items():
            raw = bundle / name
            path = raw.resolve()
            if not path.is_relative_to(bundle) or raw.is_symlink():
                raise ValueError("Backup contains an unsafe path")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                    raise ValueError("Backup checksum does not match")
        required = {
            "management.db",
            "fuseki.nq.gz",
            "instance/conf/mtw-admin.tmp",
            "instance/conf/pid_counter.json",
        }
        if not required.issubset(manifest["files"]):
            raise ValueError(
                "Backup is missing required database, RDF, keys, or counter files"
            )
        database = bundle / "management.db"
        source_config = (
            getattr(args, "config", None) or bundle / "instance/conf/mtw-docker.ini"
        )
        if not source_config.is_file() and (bundle / "instance/conf/mtw.ini").is_file():
            source_config = bundle / "instance/conf/mtw.ini"
        source_admin = bundle / "instance/conf/mtw-admin.tmp"
    else:
        database, source_config, source_admin = args.database, args.config, args.admin
        if not all((database, source_config, source_admin, args.counter)):
            raise ValueError(
                "Supply --bundle or --database, --config, --admin, and --counter"
            )
    config = load_config(source_config)
    counter = bundle / "instance/conf/pid_counter.json" if args.bundle else args.counter
    json.loads(counter.read_text(encoding="utf-8"))
    private = load_config(source_admin)
    for section, option in (
        ("adminconf", "ADMINNAME"),
        ("adminconf", "ADMINPASS"),
        ("adminconf", "SECRET_KEY"),
        ("worker", "API_KEY"),
    ):
        if not private.get(section, option):
            raise ValueError("Backup is missing administrator keys")
    docker_config(config)
    sqlite_copy(database, INSTANCE / "db/mtw.db")
    if args.bundle:
        for source in (bundle / "instance").rglob("*"):
            if source.is_file():
                if source.is_symlink():
                    raise ValueError("Backup must contain regular files")
                copy_new(source, INSTANCE / source.relative_to(bundle / "instance"))
    else:
        copy_new(source_admin, INSTANCE / "conf/mtw-admin.tmp")
        copy_new(args.counter, INSTANCE / "conf/pid_counter.json")
    config_path = INSTANCE / "conf/mtw-docker.ini"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    write_config(config, config_path)
    own_files()
    LOG.info(
        "Restore completed. Run init to validate; migrate historical databases explicitly"
    )


def clear_cache() -> None:
    """Discard derived cache files without touching sessions or locks."""
    for path in (INSTANCE / "cache").iterdir():
        if path.is_file() and not path.is_symlink():
            path.unlink()


def update_year(year: int) -> None:
    """Apply an explicit annual configuration change after stopping writers."""
    config_path = INSTANCE / "conf/mtw-docker.ini"
    config = load_config(config_path)
    previous = config.get("appconf", "TARGET_YEAR")
    years = config.get("appconf", "PREV_YEARS").split(",")
    if previous != str(year) and previous not in years:
        years.append(previous)
    config["appconf"].update(
        TARGET_YEAR=str(year),
        PREV_YEAR_DEF=(
            previous
            if previous != str(year)
            else config.get("appconf", "PREV_YEAR_DEF")
        ),
        PREV_YEARS=",".join(years),
        CREATED_AFTER=f"{year}-01-01",
        REVISED_AFTER=f"{year}-01-01",
    )
    write_config(config, config_path)
    clear_cache()
    own_files()


def main() -> None:
    """Dispatch setup, restore, health checks, and existing Waitress launchers."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(processName)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=(
            "init",
            "restore",
            "update-year",
            "web",
            "worker",
            "web-health",
            "worker-health",
        ),
    )
    parser.add_argument("--year", type=int)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--admin", type=Path)
    parser.add_argument("--counter", type=Path)
    args = parser.parse_args()
    try:
        if args.operation in ("init", "restore", "update-year"):
            import fcntl

            lock = (INSTANCE / ".setup.lock").open("a")
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.operation == "init":
            initialize()
        elif args.operation == "restore":
            restore(args)
        elif args.operation == "update-year":
            if not args.year:
                raise ValueError("update-year requires --year")
            update_year(args.year)
        elif args.operation == "web-health":
            # Static checks avoid creating a new login session on every health poll.
            with urlopen(
                "http://127.0.0.1:55930/mtw/assets-mtw/img/favicon.ico", timeout=3
            ) as response:
                if response.status != 200:
                    raise ValueError("Web server is not ready")
        elif args.operation == "worker-health":
            with urlopen("http://127.0.0.1:55933/", timeout=3) as response:
                if response.read() != b"MTW Worker API":
                    raise ValueError("Worker is not ready")
        else:
            os.execvp(
                sys.executable,
                [
                    sys.executable,
                    f"src/mtw-{args.operation if args.operation == 'worker' else 'server'}.py",
                    "--config",
                    "conf/mtw-docker.ini",
                    "--host",
                    "0.0.0.0",
                    *(["--relax"] if args.operation == "web" else []),
                ],
            )
    except Exception as error:
        LOG.error(
            "Operation failed (%s). Check configuration and retained backups",
            type(error).__name__,
        )
        if isinstance(error, ValueError):
            LOG.error("%s", error)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
