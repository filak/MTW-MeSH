"""MTW worker application factory."""

import os
import sys
from pathlib import Path

from flask import Flask

from shared import utils as mtu
from shared.logger import configure_log
from shared.resources import register_shared_templates
from shared.database_config import load_private_settings
from worker.version import WORKER_VERSION


def create_app(
    debug: bool = False,
    port: int = 5903,
    config_path: str = "conf/mtw.ini",
    server_name: str | None = None,
    relax: bool = False,
    instance_path: str | None = None,
) -> Flask | None:
    resource_dir = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1] / "application"
    )
    app = Flask(
        __name__,
        instance_relative_config=True,
        instance_path=instance_path
        or str(Path(__file__).resolve().parents[2] / "instance"),
        template_folder=None,
        static_folder=str(resource_dir / "static"),
    )
    if instance_path is not None:
        app.config["MTW_INSTANCE_DIR"] = instance_path
    register_shared_templates(app)
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    if debug or os.getenv("FLASK_DEBUG") == "1":
        app.debug = True

    app.config.update(
        APP_NAME="MTW Worker",
        APP_VER=WORKER_VERSION,
        TEMP_DIR=mtu.get_instance_dir(app, "temp"),
        local_config_file=mtu.get_instance_dir(app, config_path),
        admin_config_file=mtu.get_instance_dir(app, "conf/mtw-admin.tmp"),
    )

    with app.app_context():
        configure_log(app, "mtw_worker")
        app.logger.info(f"MTW Worker config: {config_path} - port: {port}")

        admin_config = mtu.getConfig(app.config["admin_config_file"], admin=True)
        if not admin_config:
            return None
        values = mtu.getAdminConfValue(admin_config, worker_only=True)
        if not values:
            return None
        app.config.update(values)

        local_config = mtu.getConfig(app.config["local_config_file"])
        if not local_config:
            return None
        values = mtu.getLocalConfValue(local_config)
        if not values:
            return None
        app.config.update(values)

        app.config.update(APP_HOST=app.config.get("SERVER_NAME"), SERVER_NAME=None)
        app.config.update(load_private_settings(worker_only=True))
        app.logger.info(f"Worker host: {app.config['WORKER_HOST']}")
        if relax:
            app.config["APP_RELAXED"] = True

    from worker.endpoints import api

    app.register_blueprint(api)
    return app
