"""Check or explicitly migrate an existing MTW database with Alembic."""

import argparse
import os
import configparser
import logging
import sys
from pathlib import Path

from flask import Flask

from application.modules.database_migrations import (
    source_timezone,
    upgrade_database,
    vacuum_sqlite_database,
)
from application.modules.database_setup import configure_database
from application.modules.extensions import db
from shared.database_config import database_settings, load_private_settings
from shared.utils import get_instance_dir


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(processName)s %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="conf/mtw.ini")
    parser.add_argument(
        "--upgrade",
        action="store_true",
        help="Apply the migration. Stop writers first. SQLite is backed up automatically.",
    )
    parser.add_argument(
        "--vacuum",
        action="store_true",
        help="Compact SQLite after --upgrade, including an already migrated database.",
    )
    parser.add_argument(
        "--instance-dir", default=os.getenv("MTW_INSTANCE_DIR", "instance")
    )
    args = parser.parse_args(argv)
    if args.vacuum and not args.upgrade:
        parser.error("--vacuum requires --upgrade")
    app = Flask(__name__, instance_path=str(Path(args.instance_dir).resolve()))
    app.config["MTW_INSTANCE_DIR"] = app.instance_path
    with app.app_context():
        try:
            conf = configparser.ConfigParser(interpolation=None)
            with Path(get_instance_dir(app, args.config)).open(
                encoding="utf-8-sig"
            ) as stream:
                conf.read_file(stream)
            app.config.update(database_settings(conf))
            if args.vacuum and app.config["DATABASE_TYPE"] != "sqlite":
                raise ValueError("--vacuum is supported only for SQLite")
            app.config.update(load_private_settings())
            if app.config["DATABASE_TYPE"] == "sqlite":
                if not Path(app.config["DATABASE"]).is_file():
                    raise ValueError("SQLite database does not exist")
            # Keep existing-file and column checks. Skip only the UTC revision check.
            configure_database(app, migration=True)
            zone = source_timezone(app.config["TIMEZONE"])
            print(f"Historical source timezone: {zone}. Target timezone: UTC.")
            counts = upgrade_database(
                db.engine, app.config["TIMEZONE"], check=not args.upgrade
            )
            if args.vacuum:
                try:
                    vacuum_sqlite_database(db.engine)
                except Exception:
                    print(
                        "Database is at the UTC revision, but SQLite VACUUM failed. "
                        "The migration remains committed. Keep writers stopped and retry "
                        "with --upgrade --vacuum.",
                        file=sys.stderr,
                    )
                    raise SystemExit(1) from None
        except ValueError as error:
            # Our validation errors contain locations, never timestamp contents.
            print(str(error), file=sys.stderr)
            raise SystemExit(1) from None
        except Exception:
            # Database and driver exceptions can contain credentials and row data.
            print(
                "Database migration failed. Check the database revision and retained backup before retrying.",
                file=sys.stderr,
            )
            raise SystemExit(1) from None
        finally:
            if "sqlalchemy" in app.extensions:
                db.session.remove()
                db.engine.dispose()
    if not counts:
        print("Database is already at the current revision.")
    else:
        print(f"{'Migrated' if args.upgrade else 'Validated'} rows: {counts}")
        if not args.upgrade:
            print(
                "No changes applied. Use --upgrade after stopping writers. "
                "SQLite is backed up automatically. Verify other database backups first."
            )


if __name__ == "__main__":
    main()
