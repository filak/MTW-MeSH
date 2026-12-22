"""Create a new MTW database explicitly. Never migrate an existing database."""

import argparse
import os
import configparser
import sys
from pathlib import Path

from flask import Flask

from application.modules.database_setup import configure_database, initialize_database
from application.modules.extensions import db
from shared.database_config import database_settings, load_private_settings
from shared.utils import get_instance_dir


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="conf/mtw.ini")
    parser.add_argument(
        "--instance-dir", default=os.getenv("MTW_INSTANCE_DIR", "instance")
    )
    args = parser.parse_args(argv)
    app = Flask(__name__, instance_path=str(Path(args.instance_dir).resolve()))
    app.config["MTW_INSTANCE_DIR"] = app.instance_path
    with app.app_context():
        conf = configparser.ConfigParser(interpolation=None)
        try:
            with Path(get_instance_dir(app, args.config)).open(
                encoding="utf-8-sig"
            ) as stream:
                conf.read_file(stream)
            app.config.update(database_settings(conf))
            app.config.update(load_private_settings())
            if app.config["DATABASE_TYPE"] == "sqlite":
                path = Path(app.config["DATABASE"])
                if path.exists():
                    raise ValueError(
                        "SQLite database already exists. Initialization refused."
                    )
                path.parent.mkdir(parents=True, exist_ok=True)
            configure_database(app, initialize=True)
            initialize_database()
        except Exception:
            # Driver errors can contain credentials. Do not print their text.
            print(
                "Database initialization failed. Check configuration and use an empty database.",
                file=sys.stderr,
            )
            raise SystemExit(1) from None
        finally:
            if "sqlalchemy" in app.extensions:
                db.session.remove()
                db.engine.dispose()
    print("Database initialized.")


if __name__ == "__main__":
    main()
