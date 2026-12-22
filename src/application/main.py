# -*- coding: utf-8 -*-
"""
MeSH Traslation Workflow (MTW) - Flask app factory
"""

from shared import utils as shared_utils
import datetime
import sys
from pathlib import Path
from flask import Flask
from cachelib import FileSystemCache
from requests_futures.sessions import FuturesSession

from application.custom.flask_caching.contrib.filesystemcachemsgspec import (
    FileSystemCacheMsgspec,
)
from application.modules.extensions import (
    Talisman,
    cache,
    csrf,
    paranoid,
    sess,
    limiter,
)
from application.modules import utils as mtu
from application.modules.sessions import LocalSessions
from shared.logger import configure_log
from shared.resources import register_shared_templates
from application.version import SERVER_VERSION
from application.modules.database_setup import (
    DatabaseValidationError,
    configure_database,
)
from shared.database_config import load_private_settings


def _load_app_config(app: Flask) -> bool:
    adminConfig = shared_utils.getConfig(app.config["admin_config_file"], admin=True)
    if not adminConfig:
        return False

    d = shared_utils.getAdminConfValue(adminConfig, fp=app.config["admin_config_file"])
    if not d:
        return False

    app.config.update(d)

    localConfig = shared_utils.getConfig(app.config["local_config_file"])
    if not localConfig:
        return False

    d = shared_utils.getLocalConfValue(localConfig, fp=app.config["local_config_file"])
    if not d:
        return False

    app.config.update(d)

    return True


def create_app(
    debug=False,
    port=5900,
    config_path="conf/mtw.ini",
    server_name=None,
    url_prefix="",
    static_url_path="/assets-mtw",
    relax=False,
    instance_path: str | None = None,
):

    url_prefix = url_prefix.strip().strip("/")

    if url_prefix:
        url_prefix = "/" + url_prefix
    else:
        url_prefix = "/"

    app = Flask(
        __name__,
        instance_relative_config=True,
        instance_path=instance_path
        or str(Path(__file__).resolve().parents[2] / "instance"),
        static_url_path=static_url_path,
        root_path=(
            str(Path(sys.executable).resolve().parent)
            if getattr(sys, "frozen", False)
            else None
        ),
    )

    if instance_path is not None:
        app.config["MTW_INSTANCE_DIR"] = instance_path
    register_shared_templates(app)
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    app.debug = bool(debug)

    app.config.update(
        dict(
            APPLICATION_ROOT=url_prefix,
            APP_NAME="MTW",
            APP_VER=SERVER_VERSION,
            CACHE_DIR=shared_utils.get_instance_dir(app, "cache"),
            CACHE_THRESHOLD=1000,
            CACHE_TYPE=(
                f"{FileSystemCacheMsgspec.__module__}.{FileSystemCacheMsgspec.__name__}"
            ),
            CSRF_COOKIE_HTTPONLY=True,
            CSRF_COOKIE_PATH=url_prefix,
            CSRF_COOKIE_SECURE=True,
            CSRF_COOKIE_TIMEOUT=datetime.timedelta(days=1),
            CSRF_HEADER_NAME="X-CSRFToken",
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_NAME="mtw_session",
            SESSION_COOKIE_PATH=url_prefix,
            SESSION_COOKIE_SAMESITE="Lax",
            SESSION_COOKIE_SECURE=True,
            SESSION_FILE_THRESHOLD=1000,
            SESSION_IGNORE_PATHS=["/static", static_url_path],
            SESSION_KEY_PREFIX="mtws",
            SESSION_PERMANENT=False,
            PERMANENT_SESSION_LIFETIME=3600,
            SESSION_REFRESH_EACH_REQUEST=False,
            SESSION_USE_SIGNER=True,
            SESSION_TYPE="cachelib",
            SESSION_FILE_DIR=shared_utils.get_instance_dir(app, "sessions"),
            TEMPLATES_AUTO_RELOAD=False,
            TEMP_DIR=shared_utils.get_instance_dir(app, "temp"),
            local_config_file=shared_utils.get_instance_dir(app, config_path),
            admin_config_file=shared_utils.get_instance_dir(app, "conf/mtw-admin.tmp"),
            pid_counter_file=shared_utils.get_instance_dir(
                app, "conf/pid_counter.json"
            ),
        )
    )

    with app.app_context():

        configure_log(app, "mtw_server")

        app.logger.info(f"MTW config: {config_path} - port: {port}")

        if not _load_app_config(app):
            return

        # Server settings
        app.config.update(load_private_settings())
        try:
            configure_database(app)
        except DatabaseValidationError as error:
            app.logger.error("%s", error)
            raise SystemExit(1) from None

        validate_security_config(app, allow_insecure=relax)

        if not (debug or relax):
            app.config["PREFERRED_URL_SCHEME"] = "https"
        if relax:
            app.config.update({"SERVER_NAME": None})
            app.config.update({"_RELAXED": True})

        if app.config["SERVER_NAME"]:
            app.config.update(
                {
                    "SESSION_COOKIE_DOMAIN": mtu.getCookieDomain(
                        app.config["SERVER_NAME"]
                    )
                }
            )

        # --fqdn <server_name>
        if server_name:
            app.config.update({"SERVER_NAME": server_name})
            app.config.update(
                {"SESSION_COOKIE_DOMAIN": mtu.getCookieDomain(server_name)}
            )

        sess_key_prefix = app.config["SESSION_COOKIE_NAME"].replace("__Host-", "")
        app.config.update({"CSRF_COOKIE_NAME": f"{sess_key_prefix}_csrf_token"})

        if app.config["SESSION_COOKIE_NAME"].startswith("__Host-"):
            csrf_cookie_name = app.config["CSRF_COOKIE_NAME"]
            app.config.update(
                {
                    "SESSION_COOKIE_DOMAIN": False,
                    "SESSION_COOKIE_PATH": "/",
                    "CSRF_COOKIE_DOMAIN": False,
                    "CSRF_COOKIE_NAME": f"__Host-{csrf_cookie_name}",
                    "CSRF_COOKIE_PATH": "/",
                }
            )

        app.logger.info(f"Server host: {app.config['SERVER_NAME']}")
        app.logger.info(f"Worker host: {app.config['WORKER_HOST']}")

        # Flask Extensions init

        # Cache
        cache.init_app(app)

        # Session
        app.config["SESSION_CACHELIB"] = FileSystemCache(
            cache_dir=app.config["SESSION_FILE_DIR"],
            threshold=app.config["SESSION_FILE_THRESHOLD"],
        )
        if app.config["SESSION_TYPE"] == "cachelib":
            app.session_interface = LocalSessions(app)
        else:
            sess.init_app(app)

        # Limiter
        limiter.init_app(app)

        # SeaSurf (csrf)
        csrf.init_app(app)

        # Talisman
        if not relax and not app.debug:
            # Paranoid
            paranoid.init_app(app)
            paranoid.redirect_view = url_prefix.rstrip("/") + "/"

            talisman = Talisman(  # noqa: F841
                app,
                session_cookie_secure=app.config["SESSION_COOKIE_SECURE"],
                force_https=app.config["SESSION_COOKIE_SECURE"],
                strict_transport_security=False,
                content_security_policy=app.config["GCSP"],
                content_security_policy_nonce_in=["script-src"],
            )

        from application.modules import filters  # noqa: F401
        from application.modules import routes  # noqa: F401

        app.jinja_env.globals["concept_revision"] = mtu.concept_revision
        app.extensions["mtw_worker_requests"] = FuturesSession()
        return app


def validate_security_config(app: Flask, allow_insecure: bool = False) -> None:
    """Reject development security settings in a production server."""
    if app.debug or allow_insecure:
        return
    if app.config.get("CSRF_DISABLE") or not all(
        app.config.get(key) for key in ("SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE")
    ):
        raise ValueError(
            "Production requires CSRF protection and secure session and CSRF cookies. "
            "Use a production configuration file."
        )
