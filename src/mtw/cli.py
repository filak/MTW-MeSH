"""Standard MTW console entrypoint. Docker lifecycle remains outside this module."""

import argparse
from contextlib import ExitStack
import errno
import logging
import os
from pathlib import Path
import signal
import sys
from urllib.error import URLError
from urllib.request import urlopen

from mtw.config import Settings, rdf_arguments, resolve
from mtw.instance import InstanceManager
from mtw.locking import exclusive, maintenance
from mtw.rdf import RdfManager
from shared.logger import configure_cli_log

LOG = logging.getLogger("mtw")


def parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    """Define stable commands without importing app or worker processing code."""
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for option in (
        "instance-dir",
        "config",
        "backup-dir",
        "management-dir",
        "jena-home",
        "fuseki-home",
        "fuseki-base",
        "assembler",
        "java",
        "java-options",
    ):
        common.add_argument("--" + option)
    common.add_argument(
        "--set",
        dest="set_values",
        action="append",
        default=[],
        metavar="SECTION.OPTION=VALUE",
    )
    result = argparse.ArgumentParser(
        description=__doc__, parents=[common], allow_abbrev=False
    )
    commands = result.add_subparsers(dest="command", required=True)
    rdf = commands.add_parser("rdf").add_subparsers(dest="operation", required=True)
    for operation in ("serve", "ensure", "clean", "restore", "update", "backup"):
        p = rdf.add_parser(operation)
        if operation == "serve":
            p.add_argument(
                "--ui",
                action="store_true",
                help="Anonymous local development UI; publish only on loopback",
            )
            p.add_argument("--port", type=int)
        elif operation == "backup":
            p.add_argument("--name")
        else:
            for name in ("mesh", "backup", "translations", "management-db"):
                p.add_argument("--" + name, type=Path)
            p.add_argument("--source-ns")
            p.add_argument("--target-year", dest="year", type=int)
            p.add_argument("--management-name")
            if operation in {"clean", "restore", "update"}:
                p.add_argument(
                    "--retry",
                    action="store_true",
                    help="Retain failed preparation files and restart in the same storage",
                )
    instance = commands.add_parser("instance").add_subparsers(
        dest="operation", required=True
    )
    for operation in (
        "prepare",
        "validate",
        "init",
        "restore",
        "restore-sqlite",
        "backup-sqlite",
        "update-year",
        "set-admin",
    ):
        p = instance.add_parser(operation)
        if operation == "restore":
            for name in ("bundle", "database", "admin", "counter"):
                p.add_argument("--" + name, type=Path)
        if operation == "restore-sqlite":
            p.add_argument("--database", type=Path, required=True)
        if operation == "backup-sqlite":
            p.add_argument("--name")
        if operation == "update-year":
            p.add_argument("--target-year", dest="year", type=int, required=True)
        if operation == "set-admin":
            p.add_argument("--login", required=True)
            p.add_argument("--password-file", type=Path)
    database = commands.add_parser("database").add_subparsers(
        dest="operation", required=True
    )
    database.add_parser("init")
    migrate = database.add_parser("migrate")
    migrate.add_argument("--upgrade", action="store_true")
    migrate.add_argument("--vacuum", action="store_true")
    backup = commands.add_parser("backup")
    backup.add_argument("--name")
    backup.add_argument("--management-name")
    for name in ("app", "worker", "app-health", "worker-health", "fuseki-health"):
        p = commands.add_parser(name)
        p.add_argument("--host")
        p.add_argument("--port", type=int)
        if name.startswith("app"):
            p.add_argument("--prefix")
        if name in {"app", "worker"}:
            p.add_argument("--threads", type=int, default=2)
            p.add_argument("--debug", action="store_true")
            p.add_argument(
                "--relax",
                action="store_true",
                help="Compatibility option for local evaluation only",
            )
            if name == "app":
                p.add_argument("--fqdn")
    return common, result


def endpoint(settings: Settings, args: argparse.Namespace) -> tuple[str, int, str]:
    """Share host, port, and prefix resolution between serving and health checks."""
    component = args.command.split("-")[0].upper()
    default_port = {"APP": 5900, "WORKER": 5903, "FUSEKI": 3030}[component]
    host = args.host or settings.value(component + "_BIND", "127.0.0.1")
    port = (
        args.port
        if args.port is not None
        else int(settings.value(component + "_PORT", str(default_port)))
    )
    prefix = getattr(args, "prefix", None)
    if prefix is None:
        prefix = settings.value("APP_PREFIX", "mtw")
    return host, port, "/" + prefix.strip().strip("/")


def launch(
    settings: Settings, args: argparse.Namespace, manager: InstanceManager
) -> None:
    """Run one Waitress process using the existing application factory."""
    from waitress import create_server

    host, port, prefix = endpoint(settings, args)
    options = dict(
        debug=args.debug,
        port=port,
        config_path=str(manager.runtime_config()),
        instance_path=str(settings.instance_dir),
    )
    if args.command == "app":
        from application.main import create_app

        app = create_app(
            **options, server_name=args.fqdn, url_prefix=prefix, relax=args.relax
        )
    else:
        from worker import create_app

        app = create_app(**options, relax=args.relax)
    if app is None:
        raise ValueError("Application configuration was rejected")
    server_options = dict(host=host, port=port, threads=args.threads)
    if args.command == "app":
        server_options["url_prefix"] = prefix.rstrip("/")
        if app.config.get("SERVER_NAME"):
            # ProxyFix owns forwarded headers behind the restricted app endpoint.
            server_options["clear_untrusted_proxy_headers"] = False
        if not (args.debug or args.relax):
            server_options.update(
                url_scheme="https", ident=None, server_name=app.config["SERVER_NAME"]
            )
    server = create_server(app, **server_options)

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        server.run()
    finally:
        server.close()
        signal.signal(signal.SIGTERM, previous)


def health(settings: Settings, args: argparse.Namespace) -> None:
    """Reuse existing service endpoints without creating application sessions."""
    host, port, prefix = endpoint(settings, args)
    suffix = {
        "fuseki-health": "/$/ping",
        "worker-health": "/",
        "app-health": prefix.rstrip("/") + "/assets-mtw/img/favicon.ico",
    }[args.command]
    with urlopen(f"http://{host}:{port}{suffix}", timeout=3) as response:
        if response.status != 200 or (
            args.command == "worker-health" and response.read() != b"MTW Worker API"
        ):
            raise ValueError("Service is not ready")


def require_fuseki_stopped(settings: Settings) -> None:
    """Reject offline RDF work unless the Fuseki health connection is refused."""
    args = argparse.Namespace(command="fuseki-health", host=None, port=None)
    try:
        health(settings, args)
    except URLError as error:
        reason = error.reason
        if isinstance(reason, OSError) and (
            reason.errno == errno.ECONNREFUSED
            or getattr(reason, "winerror", None) == 10061
        ):
            return
        raise ValueError(
            "Cannot confirm that Fuseki is stopped. Check fuseki-health and "
            "the configured FUSEKI_BIND and FUSEKI_PORT before retrying"
        ) from error
    except (OSError, ValueError) as error:
        raise ValueError(
            "Cannot confirm that Fuseki is stopped. Check fuseki-health and "
            "the configured FUSEKI_BIND and FUSEKI_PORT before retrying"
        ) from error
    raise ValueError("Fuseki is running. Stop Fuseki before this operation")


def dispatch(settings: Settings, args: argparse.Namespace) -> None:
    """Hold storage locks around existing management services."""
    manager = InstanceManager(settings)
    rdf = RdfManager(settings)
    if args.command == "backup" or (
        args.command == "rdf" and args.operation == "backup"
    ):
        LOG.info("Stop the MTW app, worker, and Fuseki before running this backup")
    try:
        if args.command.endswith("-health"):
            health(settings, args)
            return
        if args.command == "backup":
            require_fuseki_stopped(settings)
        if args.command == "rdf":
            if args.operation == "ensure":
                rdf_arguments(settings, args)
                if (settings.data_dir / "ready.json").is_file() and not (
                    settings.data_dir / "preparing"
                ).exists():
                    rdf.ensure(args)
                    return
            if args.operation != "serve":
                require_fuseki_stopped(settings)
            with exclusive(settings.data_dir / ".operation.lock"):
                if args.operation == "serve":
                    rdf.serve(
                        args.ui, args.port or int(settings.value("FUSEKI_PORT", "3030"))
                    )
                elif args.operation == "backup":
                    with offline(settings):
                        rdf.backup_rdf(args.name)
                else:
                    rdf_arguments(settings, args)
                    args.management_name = args.management_name or (
                        manager.require_sqlite().name
                        if args.management_db
                        else "mtw.db"
                    )
                    if args.management_db:
                        with offline(settings):
                            rdf.prepare(args)
                    elif args.operation == "ensure":
                        rdf.ensure(args)
                    else:
                        rdf.prepare(args)
                    rdf.set_owner(settings.fuseki_base)
            return
        if args.command in {"app", "worker"}:
            with exclusive(settings.instance_dir / ("." + args.command + ".lock")):
                launch(settings, args, manager)
            return
        if args.command == "instance":
            if args.operation == "validate":
                manager.validate()
                return
            if args.operation == "init" and manager.retain_initialized():
                return
        with ExitStack() as stack:
            # Always acquire RDF before instance locks when both are needed.
            if args.command == "backup":
                stack.enter_context(exclusive(settings.data_dir / ".operation.lock"))
            stack.enter_context(offline(settings))
            if args.command == "backup":
                rdf.backup(
                    args.name, args.management_name or manager.require_sqlite().name
                )
            elif args.command == "database":
                from mtw import database_init, database_migrate

                parameters = [
                    "--instance-dir",
                    str(settings.instance_dir),
                    "--config",
                    str(manager.runtime_config()),
                ]
                if args.operation == "migrate":
                    if args.upgrade:
                        parameters.append("--upgrade")
                    if args.vacuum:
                        parameters.append("--vacuum")
                    database_migrate.main(parameters)
                else:
                    database_init.main(parameters)
            elif args.operation == "init":
                manager.initialize()
            elif args.operation == "restore":
                args.config = Path(args.config).resolve() if args.config else None
                manager.restore(args)
            elif args.operation == "restore-sqlite":
                manager.restore_sqlite(args.database)
            elif args.operation == "backup-sqlite":
                manager.backup_sqlite(args.name)
            elif args.operation == "update-year":
                manager.update_year(args.year)
            elif args.operation == "set-admin":
                from mtw import admin

                parameters = [
                    "--instance-dir",
                    str(settings.instance_dir),
                    "--login",
                    args.login,
                ]
                if args.password_file:
                    parameters.extend(["--password-file", str(args.password_file)])
                admin.main(parameters)
            else:
                getattr(manager, args.operation)()
    finally:
        manager.close()


def offline(settings: Settings) -> ExitStack:
    """Refuse maintenance while CLI application processes own the instance."""
    stack = ExitStack()
    try:
        stack.enter_context(exclusive(settings.instance_dir / ".app.lock"))
        stack.enter_context(exclusive(settings.instance_dir / ".worker.lock"))
        stack.enter_context(maintenance(settings.instance_dir))
        return stack
    except BaseException:
        stack.close()
        raise


def main(argv: list[str] | None = None) -> int:
    """Return 0 on success, 1 on operation failure, 2 on usage error, or 130 on interruption."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(processName)s %(name)s %(message)s",
    )
    common, command = parser()
    # Common options can appear before or after a subcommand.
    options, remaining = common.parse_known_args(argv)
    args = command.parse_args(remaining, namespace=options)
    try:
        settings = resolve(args)
        configure_cli_log(settings.instance_dir)
        dispatch(settings, args)
        if args.command == "fuseki-health":
            print("OK")
        return 0
    except KeyboardInterrupt:
        LOG.error(
            "Operation interrupted. Retain backups and inspect incomplete destinations"
        )
        return 130
    except Exception as error:
        if args.command == "fuseki-health" and isinstance(error, URLError):
            reason = error.reason
            if isinstance(reason, OSError) and (
                reason.errno == errno.ECONNREFUSED
                or getattr(reason, "winerror", None) == 10061
            ):
                print("STOPPED")
                return 1
        LOG.error(
            "Operation failed (%s). Check configuration, storage locks, and retained backups",
            type(error).__name__,
        )
        if isinstance(error, ValueError):
            LOG.error("%s", error)
        return 1


def legacy_database(operation: str) -> None:
    """Retain instance-relative --config behavior for existing database scripts."""
    argv = sys.argv[1:]
    if "--config" in argv:
        index = argv.index("--config") + 1
        path = Path(argv[index])
        if not path.is_absolute():
            argv[index] = str(Path(os.getenv("MTW_INSTANCE_DIR", "instance")) / path)
    raise SystemExit(main(["database", operation, *argv]))


def legacy_server(component: str) -> int:
    """Keep instance-relative explicit paths and use shared configuration defaults."""
    argv = sys.argv[1:]
    instance = Path(os.getenv("MTW_INSTANCE_DIR", "instance"))
    if "--config" in argv:
        index = argv.index("--config") + 1
        path = Path(argv[index])
        if not path.is_absolute():
            argv[index] = str(instance / path)
    return main([component, *argv])
