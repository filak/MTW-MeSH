"""Standard MTW console entrypoint. Docker lifecycle remains outside this module."""

import argparse
from contextlib import ExitStack
from datetime import date
import errno
from http.client import HTTPException
import ipaddress
import logging
from pathlib import Path
import re
import signal
import tempfile
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from mtw.config import Settings, rdf_arguments, resolve
from mtw.instance import InstanceManager
from mtw.locking import exclusive, maintenance
from mtw.paths import instance_directory, rdf_input_path
from mtw.progress import progress
from mtw.rdf import RdfManager
from mtw.rdf_io import Riot, prepare_ntriples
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
    tools = commands.add_parser("tools", help="Standalone RDF tools").add_subparsers(
        dest="operation", required=True
    )
    split = tools.add_parser("nt2trx", help="Extract translation triples from RDF")
    split.add_argument(
        "inputFile", help="N-Triples, Turtle, or N-Quads, optionally gzip-compressed"
    )
    split.add_argument("--out", default="mtw-trx", help="Output filename prefix")
    convert = tools.add_parser("trx2nt", help="Convert extended UMLS TSV to N-Triples")
    convert.add_argument("inputFile")
    convert.add_argument("langCode")
    convert.add_argument("meshxPrefix")
    convert.add_argument("--out", default="mesh-trx", help="Output filename prefix")
    ns = tools.add_parser("update-ns", help="Replace a namespace in RDF")
    ns.add_argument("inputFile", type=Path)
    ns.add_argument("ns_old")
    ns.add_argument("ns_new")
    ns.add_argument("outputFile", type=Path)
    extract = tools.add_parser(
        "extract-deleted",
        help="Extract inactive backup records and optional reported deletions",
    )
    extract.add_argument("meshrdf")
    extract.add_argument("deleted", nargs="?", help="Optional deleted_mh.txt report")
    extract.add_argument(
        "--current-source",
        type=Path,
        help="Current MeSH RDF; exclude backup triples for subjects it contains",
    )
    extract.add_argument("--out", default="mesh_inactive_backup.nt")
    tools.add_parser(
        "get-inactive", help="Fetch inactive NLM records into mesh_inactive.ttl"
    )
    rdf = commands.add_parser(
        "rdf", help="Prepare, serve, and maintain RDF storage"
    ).add_subparsers(dest="operation", required=True)
    for operation, help_text in (
        ("serve", "Serve prepared RDF storage with Fuseki"),
        ("ensure", "Keep a matching prepared dataset or initialize unused storage"),
        ("clean", "Load English RDF into unused storage and build the text index"),
        ("restore", "Restore an RDF backup into unused storage"),
        ("update", "Combine new English RDF with retained translations"),
        ("backup", "Back up all RDF graphs from a stopped triplestore"),
        ("rebuild-lookup", "Rebuild the translation duplicate lookup"),
    ):
        p = rdf.add_parser(operation, help=help_text)
        if operation == "serve":
            p.add_argument(
                "--ui",
                action="store_true",
                help="Anonymous local development UI; publish only on loopback",
            )
            p.add_argument("--port", type=int)
        elif operation == "backup":
            p.add_argument("--name")
        elif operation == "rebuild-lookup":
            pass
        else:
            for name in ("mesh", "backup", "translations", "management-db"):
                p.add_argument("--" + name, type=Path)
            p.add_argument("--source-ns")
            p.add_argument("--target-year", dest="year", type=int)
            p.add_argument("--management-name")
            if operation == "update":
                p.add_argument(
                    "--inactive",
                    type=Path,
                    help="Prepared inactive RDF supplement; requires --translations",
                )
                p.add_argument(
                    "--deleted",
                    type=Path,
                    help="Optional deleted_mh.txt; requires --backup",
                )
            if operation in {"clean", "restore", "update"}:
                p.add_argument(
                    "--retry",
                    action="store_true",
                    help="Retain failed preparation files and restart in the same storage",
                )
    instance = commands.add_parser(
        "instance", help="Prepare, validate, and maintain an instance"
    ).add_subparsers(dest="operation", required=True)
    for operation, help_text in (
        ("prepare", "Copy missing defaults and create instance directories"),
        ("validate", "Validate instance configuration without migrating data"),
        ("init", "Initialize SQLite or validate an existing instance"),
        ("restore", "Restore instance files from a backup"),
        ("restore-sqlite", "Restore SQLite into an unused configured filename"),
        ("backup-sqlite", "Create an integrity-checked SQLite backup"),
        ("update-year", "Update year history and clear derived caches"),
        ("set-admin", "Replace administrator credentials or rotate the worker API key"),
    ):
        p = instance.add_parser(operation, help=help_text)
        if operation == "init":
            p.add_argument(
                "--empty-counter",
                action="store_true",
                help=(
                    "Create a missing counter after confirming RDF has no identifiers "
                    "for the configured concept prefix and target year"
                ),
            )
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
            action = p.add_mutually_exclusive_group(required=True)
            action.add_argument("--login")
            action.add_argument(
                "--worker", action="store_true", help="Rotate only the worker API key"
            )
            password = p.add_mutually_exclusive_group()
            password.add_argument("--password-file", type=Path)
            password.add_argument(
                "--pwd",
                help="Legacy password option. Prefer the prompt or --password-file.",
            )
    database = commands.add_parser(
        "database", help="Initialize or migrate the relational database"
    ).add_subparsers(dest="operation", required=True)
    database.add_parser("init", help="Initialize an empty relational database")
    migrate = database.add_parser(
        "migrate", help="Validate or apply database schema migrations"
    )
    migrate.add_argument("--upgrade", action="store_true")
    migrate.add_argument("--vacuum", action="store_true")
    backup = commands.add_parser("backup", help="Create a portable backup set")
    backup.add_argument("--name")
    backup.add_argument("--management-name")
    for name, help_text in (
        ("app", "Start the MTW app service"),
        ("worker", "Start the worker service"),
        ("app-health", "Check the MTW app endpoint"),
        ("worker-health", "Check the worker endpoint"),
        ("fuseki-health", "Check the Fuseki endpoint"),
    ):
        p = commands.add_parser(name, help=help_text)
        p.add_argument("--host")
        p.add_argument("--port", type=int)
        if name.startswith("app"):
            p.add_argument("--prefix")
        if name in {"app", "worker"}:
            p.add_argument("--threads", type=int)
            p.add_argument("--debug", action="store_true")
            p.add_argument(
                "--relax",
                action="store_true",
                help="Compatibility option for local evaluation only",
            )
            if name == "app":
                p.add_argument("--fqdn")
    return common, result


def _tool(args: argparse.Namespace) -> int:
    instance = instance_directory(args.instance_dir)
    for name in (
        "inputFile",
        "meshrdf",
        "deleted",
        "current_source",
        "out",
        "outputFile",
    ):
        filename = getattr(args, name, None)
        if filename is not None:
            path = rdf_input_path(filename, instance)
            setattr(args, name, path if isinstance(filename, Path) else str(path))
    if args.operation in {"nt2trx", "trx2nt"} and not Path(args.inputFile).is_file():
        raise ValueError(f"Input file not found: {args.inputFile}")
    for name in ("out", "outputFile"):
        filename = getattr(args, name, None)
        if filename is not None:
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
    if args.operation == "trx2nt":
        from mtw.trx2nt import procFile

        with progress(LOG, f"Converting UMLS TSV to RDF: {args.inputFile}"):
            procFile(args.inputFile, args.meshxPrefix, args.out, args.langCode)
        LOG.info("RDF output prefix: %s", args.out)
        return 0
    if args.operation == "get-inactive":
        from mtw.get_inactive import main

        return main(rdf_input_path("mesh_inactive.ttl", instance))
    original = Path(
        args.meshrdf if args.operation == "extract-deleted" else args.inputFile
    )
    if args.operation == "update-ns":
        destination = args.outputFile
    elif args.operation == "nt2trx":
        destination = Path(f"{args.out}_{date.today().isoformat()}.nt.gz")
    else:
        destination = Path(args.out)
        if (
            args.deleted is not None
            and destination.resolve() == Path(args.deleted).resolve()
        ):
            raise ValueError("The output must differ from the deletion report")
        if (
            args.current_source is not None
            and destination.resolve() == args.current_source.resolve()
        ):
            raise ValueError("The output must differ from the current source")
    if original.resolve() == destination.resolve():
        raise ValueError("Select a different output file")
    riot = Riot.from_options(args.java, args.jena_home, args.java_options)
    with tempfile.TemporaryDirectory(prefix="mtw-tool-rdf-") as temporary:
        prepared = prepare_ntriples(
            original, Path(temporary) / "input.nt.gz", riot.run, riot.dump_gzip
        )
        if args.operation == "nt2trx":
            from mtw.splitter import getSubset

            with progress(LOG, f"Extracting RDF translations: {original}"):
                getSubset(str(prepared), args.out)
            LOG.info("Translation output: %s", destination)
        elif args.operation == "update-ns":
            from mtw.namespaces import replace_namespaces

            with progress(LOG, f"Replacing RDF namespaces: {original}"):
                count = replace_namespaces(
                    prepared,
                    destination,
                    re.compile(re.escape("<" + args.ns_old)),
                    "<" + args.ns_new,
                )
            LOG.info("Namespace replacement wrote %s triples to %s", count, destination)
            print({"triplesCount": count})
        else:
            from mtw.extract_deleted import extract_deleted

            current_source = None
            if args.current_source is not None:
                current_source = prepare_ntriples(
                    args.current_source,
                    Path(temporary) / "current-source.nt.gz",
                    riot.run,
                    riot.dump_gzip,
                )
            with progress(LOG, f"Extracting deleted RDF records: {original}"):
                count = extract_deleted(
                    prepared, args.deleted, destination, current_source=current_source
                )
            LOG.info(
                "Deleted-record extraction wrote %s triples to %s", count, destination
            )
    return 0


def endpoint(settings: Settings, args: argparse.Namespace) -> tuple[str, int, str]:
    """Share host, port, and prefix resolution between serving and health checks."""
    component = args.command.split("-")[0].upper()
    default_port = {"APP": 5900, "WORKER": 5903, "FUSEKI": 3030}[component]
    host = (
        args.host
        if args.host is not None
        else settings.value(component + "_BIND", "127.0.0.1")
    )
    if not re.fullmatch(r"[a-zA-Z0-9._:-]+", host):
        raise ValueError(f"Invalid {component}_BIND host")
    if ":" in host:
        ipaddress.IPv6Address(host)
    port = (
        args.port
        if args.port is not None
        else settings.value(component + "_PORT", str(default_port))
    )
    port = _number(component + "_PORT", port, 1, 65535)
    if component != "APP":
        return host, port, "/"
    prefix = getattr(args, "prefix", None)
    if prefix is None:
        prefix = settings.value("APP_PREFIX", "mtw")
    prefix = prefix.strip().strip("/")
    if re.search(r"[?#\\\s\x00-\x1f]", prefix) or any(
        part in {".", ".."} for part in prefix.split("/")
    ):
        raise ValueError("Invalid APP_PREFIX")
    return host, port, "/" + prefix


def _number(name: str, raw: str | int, minimum: int, maximum: int) -> int:
    if str(raw).isdecimal() and minimum <= int(raw) <= maximum:
        return int(raw)
    raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def _wait_for_dependencies(
    settings: Settings, config: dict, attempts: int, delay: int
) -> None:
    for service, key in (("worker", "WORKER_HOST"), ("fuseki", "SPARQL_HOST")):
        base = config[key]
        parts = urlsplit(base)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.query
            or parts.fragment
        ):
            raise ValueError(f"Invalid {key} service URL")
        probe = argparse.Namespace(command=service + "-health")
        for attempt in range(1, attempts + 1):
            try:
                health(settings, probe, base_url=base)
                break
            except (OSError, ValueError, HTTPException) as error:
                LOG.warning(
                    "%s health check failed (%s), attempt %d/%d",
                    service,
                    type(error).__name__,
                    attempt,
                    attempts,
                )
                if attempt == attempts:
                    raise ValueError(
                        f"{service} unavailable. Check {key} and start {service} before the app."
                    ) from error
                time.sleep(delay)


def launch(
    settings: Settings, args: argparse.Namespace, manager: InstanceManager
) -> None:
    """Run one Waitress process using the existing application factory."""
    from waitress import create_server

    host, port, prefix = endpoint(settings, args)
    name = args.command.upper() + "_THREADS"
    threads = args.threads if args.threads is not None else settings.value(name, "2")
    server_options = dict(
        host=host,
        port=port,
        threads=_number(name, threads, 1, 256),
        expose_tracebacks=False,
        clear_untrusted_proxy_headers=True,
        asyncore_loop_timeout=1,
    )
    if args.command == "app":
        proxy = settings.value("APP_TRUSTED_PROXY", "").strip()
        if proxy:
            try:
                address = ipaddress.ip_address(proxy)
            except ValueError:
                raise ValueError(
                    "APP_TRUSTED_PROXY requires one proxy IP address"
                ) from None
            if address.is_unspecified or address.is_multicast:
                raise ValueError("APP_TRUSTED_PROXY requires a unicast address")
            server_options.update(
                trusted_proxy=str(address),
                trusted_proxy_count=1,
                trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"},
            )
        attempts = _number(
            "STARTUP_ATTEMPTS", settings.value("STARTUP_ATTEMPTS", "5"), 1, 60
        )
        delay = _number(
            "STARTUP_INTERVAL", settings.value("STARTUP_INTERVAL", "2"), 0, 60
        )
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
    if args.command == "app":
        _wait_for_dependencies(settings, app.config, attempts, delay)
        server_options["url_prefix"] = prefix.rstrip("/")
        if not (args.debug or args.relax):
            server_options.update(
                url_scheme="https", ident=None, server_name=app.config["SERVER_NAME"]
            )
    server = create_server(app, **server_options)
    try:
        server.run()
    finally:
        # A second signal must not unwind the lifetime lock during draining.
        signals = [signal.SIGTERM, signal.SIGINT]
        if hasattr(signal, "SIGBREAK"):
            signals.append(signal.SIGBREAK)
        with ExitStack() as stack:
            for sig in signals:
                previous = signal.signal(sig, signal.SIG_IGN)
                stack.callback(signal.signal, sig, previous)
            try:
                server.close()
            finally:
                _drain(server, app)


def _drain(server, app) -> None:
    from waitress.task import ThreadedTaskDispatcher

    dispatcher = server.task_dispatcher
    if isinstance(dispatcher, ThreadedTaskDispatcher):
        # Waitress 3.0.2 can return from shutdown with active tasks after 5 s.
        dispatcher.shutdown(cancel_pending=True, timeout=0)
        with dispatcher.thread_exit_cv:
            dispatcher.thread_exit_cv.wait_for(lambda: not dispatcher.threads)
    requests = getattr(app, "extensions", {}).get("mtw_worker_requests")
    if requests is not None:
        requests.executor.shutdown(wait=True, cancel_futures=True)
        requests.close()


def health(
    settings: Settings, args: argparse.Namespace, *, base_url: str | None = None
) -> None:
    """Check a local listener or the app's configured upstream URL."""
    if base_url is None:
        host, port, prefix = endpoint(settings, args)
        if ":" in host:
            host = f"[{host}]"
        base_url = f"http://{host}:{port}"
    else:
        prefix = "/"
    suffix = {
        "fuseki-health": "/$/ping",
        "worker-health": "/",
        "app-health": prefix.rstrip("/") + "/assets-mtw/img/favicon.ico",
    }[args.command]
    with urlopen(base_url.rstrip("/") + suffix, timeout=3) as response:
        if response.status != 200 or (
            args.command == "worker-health" and response.read(15) != b"MTW Worker API"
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
                elif args.operation == "rebuild-lookup":
                    with offline(settings):
                        rdf.rebuild_term_lookup()
                else:
                    rdf_arguments(settings, args)
                    args.management_name = args.management_name or (
                        manager.require_sqlite().name
                        if args.management_db
                        else "mtw.db"
                    )
                    with offline(settings):
                        if args.operation == "ensure":
                            rdf.ensure(args)
                        else:
                            rdf.prepare(args)
                    rdf.set_owner(settings.fuseki_base)
            return
        if args.command in {"app", "worker"}:
            with ExitStack() as stack:
                signals = [signal.SIGTERM, signal.SIGINT]
                if hasattr(signal, "SIGBREAK"):
                    signals.append(signal.SIGBREAK)
                for sig in signals:
                    previous = signal.signal(sig, _interrupt)
                    stack.callback(signal.signal, sig, previous)
                stack.enter_context(
                    exclusive(settings.instance_dir / ("." + args.command + ".lock"))
                )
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
                manager.initialize(empty_counter=args.empty_counter)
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

                parameters = ["--instance-dir", str(settings.instance_dir)]
                if args.worker:
                    parameters.append("--worker")
                else:
                    parameters.extend(["--login", args.login])
                if args.pwd is not None:
                    parameters.append("--pwd=" + args.pwd)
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
    if getattr(args, "worker", False) and (args.password_file or args.pwd is not None):
        command.error("--worker does not accept a password")
    try:
        if args.command == "tools":
            configure_cli_log(instance_directory(args.instance_dir))
            LOG.info("Starting tool: %s", args.operation)
            result = _tool(args)
            LOG.log(
                logging.INFO if result == 0 else logging.ERROR,
                "Tool %s %s",
                args.operation,
                "completed" if result == 0 else "failed",
            )
            return result
        settings = resolve(args)
        configure_cli_log(settings.instance_dir)
        if args.command == "rdf":
            LOG.info("Starting RDF operation: %s", args.operation)
        dispatch(settings, args)
        if args.command == "rdf":
            LOG.info("RDF operation %s completed", args.operation)
        if args.command == "fuseki-health":
            print("OK")
        return 0
    except KeyboardInterrupt:
        if args.command in {"app", "worker"}:
            LOG.info("%s startup interrupted", args.command)
            return 130
        LOG.error(
            "Operation interrupted. Retain backups and inspect incomplete destinations"
        )
        return 130
    except Exception as error:
        if args.command == "tools":
            LOG.error("%s failed (%s): %s", args.operation, type(error).__name__, error)
            return 1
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
        if isinstance(error, (ValueError, FileNotFoundError)):
            LOG.error("%s", error)
        return 1
