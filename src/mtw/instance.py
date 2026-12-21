"""Management services shared by native and container commands."""

import argparse
import configparser
from mtw.files import staged
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
from mtw.config import Settings
from mtw.paths import data_directory

LOG = logging.getLogger("mtw.instance")


class InstanceManager:

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.INSTANCE = settings.instance_dir
        self.DEFAULTS = settings.defaults
        self.temporary_config = None

    def copy_new(self, source: Path, target: Path) -> None:
        """Copy a regular file without replacing an existing destination."""
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as incoming, target.open("xb") as output:
            shutil.copyfileobj(incoming, output)
        target.chmod(0o600)

    @staticmethod
    def validate_sqlite_revision(connection: sqlite3.Connection) -> None:
        """Require the supported schema marker before restoring SQLite."""
        from application.modules.database_migrations import latest_revision

        expected = latest_revision()
        try:
            revisions = connection.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchall()
        except sqlite3.Error:
            revisions = []
        if revisions != [(expected,)]:
            raise ValueError(
                "Unsupported database version for restore. "
                f"Required Alembic revision: {expected}. "
                "Migrate a separate copy with the matching MTW CLI before restoring. "
                "Keep the original backup unchanged."
            )

    def validate_restore_source(self, source: Path) -> None:
        """Reject incompatible management data before preparing RDF storage."""
        with closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as connection:
            self.validate_sqlite_revision(connection)

    def sqlite_copy(
        self, source: Path, target: Path, *, require_current: bool = False
    ) -> None:
        """Create and verify an exclusive SQLite backup."""
        with closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as original:
            if original.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite backup failed integrity_check")
            if require_current:
                self.validate_sqlite_revision(original)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch(mode=0o600, exist_ok=False)
            try:
                with closing(sqlite3.connect(target)) as destination:
                    original.backup(destination)
                    if destination.execute("PRAGMA integrity_check").fetchall() != [
                        ("ok",)
                    ]:
                        raise ValueError("SQLite restore failed integrity_check")
            except BaseException:
                target.unlink()
                raise

    def load_config(self, path: Path) -> configparser.ConfigParser:
        """Read literal INI values, including percent signs."""
        config = configparser.ConfigParser(interpolation=None)
        with path.open(encoding="utf-8-sig") as stream:
            config.read_file(stream)
        return config

    def write_config(self, config: configparser.ConfigParser, path: Path) -> None:
        """Replace a configuration file after writing it completely."""
        with staged(path) as pending, pending.open("w", encoding="utf-8") as stream:
            config.write(stream)

    def _template_only(self) -> bool:
        """The Windows package supplies only the public INI template."""
        conf = self.DEFAULTS / "conf"
        return (conf / "mtw-dist.ini").is_file() and not (conf / "mtw.ini").is_file()

    def _config_instructions(self) -> str:
        if self._template_only():
            return (
                "Copy conf/mtw-dist.ini to conf/mtw.ini manually and edit conf/mtw.ini."
            )
        return "Review conf/mtw.ini."

    def selected_config(self) -> Path:
        """Use the prepared host configuration for every installation stage."""
        path = self.settings.config_path
        if path.name.lower() == "mtw-dist.ini" and self._template_only():
            raise ValueError(
                f"{path} is an installation template. {self._config_instructions()}"
            )
        if not path.is_file():
            raise ValueError(
                f"Missing configuration file: {path}. "
                f'Run mtw instance prepare --instance-dir "{self.INSTANCE}". '
                f"{self._config_instructions()} "
                "If you selected a different INI, correct --config or MTW_CONFIG."
            )
        return path

    def runtime_config(self) -> Path:
        """Apply container settings to a private, temporary copy of the selected INI."""
        self.selected_config()
        if self.temporary_config is None:
            self.temporary_config = self.settings.runtime_config()
        return self.temporary_config

    def close(self) -> None:
        """Remove a private runtime configuration after the operation finishes."""
        if self.temporary_config is not None:
            self.temporary_config.unlink(missing_ok=True)

    def own_files(self) -> None:
        """Give the configured runtime user access to this installation's files."""
        if not os.getenv("MTW_UID") or not hasattr(os, "chown") or os.geteuid() != 0:
            return
        uid, gid = (
            int(os.getenv("MTW_UID", "1000")),
            int(os.getenv("MTW_GID", "1000")),
        )
        data = data_directory(self.INSTANCE)
        roots = (
            (self.INSTANCE,)
            if data.is_relative_to(self.INSTANCE)
            else (self.INSTANCE, data)
        )
        for root in roots:
            for path in [root, *root.rglob("*")]:
                if path.exists() and not path.is_symlink():
                    os.chown(path, uid, gid)

    def prepare(self) -> None:
        """Create host directories and copy missing defaults without opening databases."""
        legacy = self.INSTANCE / "conf/mtw-docker.ini"
        template_only = self._template_only()
        if (
            not template_only
            and legacy.is_file()
            and not (self.INSTANCE / "conf/mtw.ini").exists()
        ):
            self.copy_new(legacy, self.INSTANCE / "conf/mtw.ini")
        patterns = (
            "conf/mtw-dist.ini" if template_only else "conf/mtw.ini",
            "conf/mesh.ttl",
            "conf/mesh_tree_top_cs.json",
            "conf/mesh_tree_top_fr.json",
            "conf/norm_chars_table.tsv.txt",
            "conf/cred/mtw.secrets.example.ini",
            "resources/**/*",
        )
        for source in (
            path for pattern in patterns for path in self.DEFAULTS.glob(pattern)
        ):
            if source.is_file():
                target = self.INSTANCE / source.relative_to(self.DEFAULTS)
                if not target.exists():
                    self.copy_new(source, target)
        for directory in (
            "cache",
            "sessions",
            "temp",
            "logs",
            "conf/cred",
        ):
            (self.INSTANCE / directory).mkdir(parents=True, exist_ok=True)
        data = data_directory(self.INSTANCE)
        for directory in (
            "out",
            "lookups",
            "imports/db",
            "imports/rdf",
            "backups/db",
            "backups/rdf",
            "backups/sets",
        ):
            (data / directory).mkdir(parents=True, exist_ok=True)
        for name in (".app.lock", ".worker.lock", ".setup.lock"):
            # Docker overlays these exact files as writable coordination points.
            with (self.INSTANCE / name).open("a+b"):
                pass
        structure = self.INSTANCE / "resources/mtw/structure.json"
        output_structure = data / "out/structure.json"
        if structure.is_file() and not output_structure.exists():
            self.copy_new(structure, output_structure)
        self.own_files()
        LOG.info("Instance prepared at %s", self.INSTANCE)
        if not self.settings.config_path.is_file():
            LOG.info(self._config_instructions())

    def validate(self) -> None:
        """Reject incomplete application configuration before RDF preparation."""
        self.selected_config()
        config = self.settings.config
        for section, options in {
            "appconf": (
                "TARGET_YEAR",
                "PREV_YEAR_DEF",
                "PREV_YEARS",
                "CREATED_AFTER",
                "REVISED_AFTER",
            ),
            "sparqlconf": ("TARGET_LANG", "TARGET_NS"),
            "flowconf": ("ROLES", "DESC_NOTES", "TRX_NOTES"),
        }.items():
            for option in options:
                if not config.get(section, option, fallback="").strip():
                    raise ValueError(
                        f"Missing configuration value: [{section}] {option}"
                    )
        int(config["appconf"]["TARGET_YEAR"])
        for option in ("CACHING", "GCSP"):
            json.loads(config.get("appconf", option, fallback="{}"))
        database = self.database_path()
        if (
            database is not None
            and not database.exists()
            and any(
                (
                    (self.INSTANCE / marker).exists()
                    for marker in (
                        ".docker-database-initialized",
                        ".docker-image.json",
                        "conf/mtw-docker.ini",
                    )
                )
            )
        ):
            raise ValueError(
                "Existing instance is missing SQLite. Restore its matching database; initialization refused"
            )
        LOG.info("Installation configuration validated")

    def backup_sqlite(self, name: str | None) -> None:
        """Write an integrity-checked SQLite backup directly to the host backup mount."""
        name = name or datetime.now(timezone.utc).strftime("mtw-%Y%m%dT%H%M%S-%fZ.bak")
        if Path(name).name != name or not name.endswith(".bak"):
            raise ValueError("SQLite backup name must be a basename ending in .bak")
        target = self.settings.backup_dir / "db" / name
        self.sqlite_copy(self.require_sqlite(), target)
        target.chmod(0o600)
        if hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(
                target,
                int(os.getenv("MTW_UID", "1000")),
                int(os.getenv("MTW_GID", "1000")),
            )
        LOG.info("SQLite backup saved: %s", target.name)

    def restore_sqlite(self, source: Path | None) -> None:
        """Restore SQLite alone without initializing or migrating the database."""
        if source is None:
            raise ValueError("restore-sqlite requires --database")
        self.sqlite_copy(source, self.require_sqlite(), require_current=True)
        self.own_files()
        LOG.info("SQLite restored; integrity and database version checked")

    def initialize(self, *, empty_counter: bool = False) -> None:
        """Initialize a new database or validate an existing installation."""
        self.validate()
        config_path = self.runtime_config()
        config = self.load_config(config_path)
        database = self.database_path()
        admin = self.INSTANCE / "conf/mtw-admin.tmp"
        counter = self.INSTANCE / "conf/pid_counter.json"
        existing_database = database is None or database.exists()
        if existing_database and not counter.is_file() and not empty_counter:
            raise ValueError(
                "Existing database requires its matching concept counter. "
                "Restore the counter before startup. If RDF has no identifiers for "
                "the configured concept prefix and target year, "
                "use instance init --empty-counter."
            )
        if (database is None or database.exists()) and (not admin.exists()):
            raise ValueError(
                "Existing database requires its matching administrator configuration"
            )
        if not counter.exists():
            template = self.INSTANCE / "resources/mtw/pid_counter.json"
            if not template.is_file():
                raise ValueError(f"Missing concept counter template: {template}")
            self.copy_new(template, counter)
        if not admin.exists():
            import bcrypt

            password = secrets.token_urlsafe(24)
            credential = self.INSTANCE / "conf/cred/docker-initial-admin-password.txt"
            with credential.open("x", encoding="utf-8") as stream:
                stream.write(password + "\n")
            credential.chmod(384)
            private = configparser.ConfigParser(interpolation=None)
            private["adminconf"] = {
                "ADMINNAME": os.getenv("MTW_ADMIN_LOGIN", "admin"),
                "ADMINPASS": bcrypt.hashpw(
                    password.encode(), bcrypt.gensalt()
                ).decode(),
                "SECRET_KEY": secrets.token_urlsafe(32),
            }
            private["worker"] = {"API_KEY": secrets.token_urlsafe(32)}
            with admin.open("x", encoding="utf-8") as stream:
                private.write(stream)
            admin.chmod(384)
            LOG.info("Initial password saved: %s", credential)
        if database is not None and not database.exists():
            (self.INSTANCE / ".docker-database-initialized").touch(exist_ok=True)
            from mtw import database_init

            database_init.main(
                ["--instance-dir", str(self.INSTANCE), "--config", str(config_path)]
            )
        self.validate_database(config)
        (self.INSTANCE / ".docker-database-initialized").touch(exist_ok=True)
        rdf = self.settings.data_dir / "ready.json"
        if rdf.is_file():
            signature = hashlib.sha256(rdf.read_bytes()).hexdigest()
            marker = self.INSTANCE / ".docker-rdf.sha256"
            if not marker.is_file() or marker.read_text(encoding="utf-8") != signature:
                self.clear_cache()
                with staged(marker) as pending:
                    pending.write_text(signature, encoding="utf-8")
        from application.version import SERVER_VERSION
        from worker.version import WORKER_VERSION

        with staged(self.INSTANCE / ".docker-image.json") as pending:
            pending.write_text(
                json.dumps({"app": SERVER_VERSION, "worker": WORKER_VERSION}),
                encoding="utf-8",
            )
        self.own_files()
        if hasattr(os, "chown") and os.geteuid() == 0:
            uid, gid = (
                int(os.getenv("MTW_UID", "1000")),
                int(os.getenv("MTW_GID", "1000")),
            )
            directory = self.settings.backup_dir
            if directory.is_dir():
                os.chown(directory, uid, gid)
        LOG.info(
            "SQLite and instance files are ready; existing configuration and keys retained"
        )

    def restore(self, args: argparse.Namespace) -> None:
        """Restore a supported database and instance files into unused storage."""
        if self.require_sqlite().exists() or any(
            (
                (self.INSTANCE / name).exists()
                for name in (
                    "conf/mtw.ini",
                    "conf/mtw-docker.ini",
                    ".docker-database-initialized",
                )
            )
        ):
            raise ValueError(
                "Restore requires a fresh instance directory and SQLite volume"
            )
        if args.bundle:
            bundle = args.bundle.resolve()
            manifest = json.loads(
                (bundle / "manifest.json").read_text(encoding="utf-8")
            )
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
                getattr(args, "config", None) or bundle / "instance/conf/mtw.ini"
            )
            if (
                not source_config.is_file()
                and (bundle / "instance/conf/mtw-docker.ini").is_file()
            ):
                source_config = bundle / "instance/conf/mtw-docker.ini"
            source_admin = bundle / "instance/conf/mtw-admin.tmp"
        else:
            database, source_config, source_admin = (
                args.database,
                args.config,
                args.admin,
            )
            if not all((database, source_config, source_admin, args.counter)):
                raise ValueError(
                    "Supply --bundle or --database, --config, --admin, and --counter"
                )
        config = self.load_config(source_config)
        counter = (
            bundle / "instance/conf/pid_counter.json" if args.bundle else args.counter
        )
        json.loads(counter.read_text(encoding="utf-8"))
        private = self.load_config(source_admin)
        for section, option in (
            ("adminconf", "ADMINNAME"),
            ("adminconf", "ADMINPASS"),
            ("adminconf", "SECRET_KEY"),
            ("worker", "API_KEY"),
        ):
            if not private.get(section, option):
                raise ValueError("Backup is missing administrator keys")
        effective = self.load_config(source_config)
        self.settings.overlay(effective)
        destination = self.database_path(effective)
        if destination is None:
            raise ValueError(
                "Bundle restore supports SQLite only; use native server database restore procedures"
            )
        self.sqlite_copy(database, destination, require_current=True)
        if args.bundle:
            for source in (bundle / "instance").rglob("*"):
                if source.is_file():
                    if source.is_symlink():
                        raise ValueError("Backup must contain regular files")
                    self.copy_new(
                        source, self.INSTANCE / source.relative_to(bundle / "instance")
                    )
        else:
            self.copy_new(source_admin, self.INSTANCE / "conf/mtw-admin.tmp")
            self.copy_new(args.counter, self.INSTANCE / "conf/pid_counter.json")
        config_path = self.settings.config_path
        config_path.parent.mkdir(parents=True, exist_ok=True)
        self.write_config(config, config_path)
        self.own_files()
        LOG.info("Restore completed. Run init to validate the restored instance")

    def clear_cache(self) -> None:
        """Discard derived cache files without touching sessions or locks."""
        for path in (self.INSTANCE / "cache").glob("*"):
            if path.is_file() and (not path.is_symlink()):
                path.unlink()

    def update_year(self, year: int) -> None:
        """Apply an explicit annual configuration change after stopping writers."""
        config_path = self.selected_config()
        config = self.load_config(config_path)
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
        self.write_config(config, config_path)
        self.clear_cache()
        self.own_files()

    def database_path(
        self, config: configparser.ConfigParser | None = None
    ) -> Path | None:
        """Resolve the configured SQLite filename without creating a database."""
        from flask import Flask
        from shared.database_config import database_settings

        config = self.settings.config if config is None else config
        app = Flask(__name__, instance_path=str(self.INSTANCE))
        app.config["MTW_INSTANCE_DIR"] = app.instance_path
        with app.app_context():
            values = database_settings(config)
        return Path(values["DATABASE"]) if values["DATABASE_TYPE"] == "sqlite" else None

    def require_sqlite(self) -> Path:
        """Reject SQLite-only commands for a server database."""
        path = self.database_path()
        if path is None:
            raise ValueError(
                "Use native database backup/restore procedures for MSSQL or PostgreSQL"
            )
        return path

    def validate_database(self, config: configparser.ConfigParser) -> None:
        """Validate the existing schema without changing instance files."""
        from flask import Flask
        from application.modules.database_setup import configure_database
        from application.modules.extensions import db
        from shared.database_config import database_settings, load_private_settings

        app = Flask(__name__, instance_path=str(self.INSTANCE))
        app.config["MTW_INSTANCE_DIR"] = app.instance_path
        with app.app_context():
            app.config.update(database_settings(config))
            app.config.update(load_private_settings())
            try:
                configure_database(app)
            finally:
                if "sqlalchemy" in app.extensions:
                    db.session.remove()
                    db.engine.dispose()

    def retain_initialized(self) -> bool:
        """Allow Compose to repeat completed initialization while services run."""
        if not (self.INSTANCE / ".docker-database-initialized").is_file():
            return False
        for name in ("conf/mtw-admin.tmp", "conf/pid_counter.json"):
            if not (self.INSTANCE / name).is_file():
                return False
        rdf = self.settings.data_dir / "ready.json"
        marker = self.INSTANCE / ".docker-rdf.sha256"
        if rdf.is_file() and (
            not marker.is_file()
            or marker.read_text(encoding="utf-8")
            != hashlib.sha256(rdf.read_bytes()).hexdigest()
        ):
            return False
        self.validate()
        self.validate_database(self.settings.config)
        LOG.info("Existing installation validated")
        return True
