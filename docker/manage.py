"""Explicit, offline preparation of the MTW Fuseki dataset."""

import argparse
import configparser
from contextlib import closing
import gzip
import hashlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlparse
from urllib.request import urlopen

DATA = Path("/data")
CONFIG = Path("/opt/mtw/mesh.ttl")
JAR = "/opt/fuseki/fuseki-server.jar"
LOG = logging.getLogger("mtw-mesh")


def run(*args: str) -> None:
    """Run a Jena command and stop if it fails."""
    subprocess.run(args, check=True)


def fingerprint(path: Path) -> str:
    """Compute a file checksum without loading the file into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def restore_management(source: Path, name: str, directory: Path | None = None) -> None:
    """Restore a consistent SQLite copy without replacing an existing file."""
    if Path(name).name != name or not name.endswith(".db"):
        raise ValueError("Management filename must be a basename ending in .db")
    target = (directory if directory is not None else Path("/management")) / name
    with closing(
        sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    ) as original:
        if original.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Management backup failed integrity_check")
        # Exclusive creation prevents accidental replacement, including empty files.
        with target.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(target)) as restored:
                original.backup(restored)
                if restored.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError(
                        "Restored management database failed integrity_check"
                    )
            target.chmod(0o600)
            if hasattr(os, "chown") and os.geteuid() == 0:
                owner = target.parent.stat()
                os.chown(target, owner.st_uid, owner.st_gid)
        except Exception:
            target.unlink()
            raise


def extract_translation(source: Path, target: Path) -> None:
    """Use the existing MTW splitter on an N-Triples backup."""
    if not source.name.lower().endswith((".nt", ".nt.gz")):
        raise ValueError(
            "Splitting requires .nt or .nt.gz; use --translations otherwise"
        )
    spec = importlib.util.spec_from_file_location("splitter", "/opt/mtw/mesh-nt2trx.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with gzip.open(target, "wt", encoding="utf-8"):
        pass
    result = module.getSubsetFrom(str(source), str(target))
    if not result["triplesFound"]:
        raise ValueError("Backup contains no translation predicates")


def prepare(args: argparse.Namespace) -> None:
    """Load a fresh store, build its index, and mark successful completion."""
    if any(path.name != ".operation.lock" for path in DATA.iterdir()):
        raise ValueError(
            "Destination volume is not empty. Select a new MTW_DATA_VOLUME"
        )
    if args.operation == "restore":
        if not args.backup or args.mesh or args.url or args.translations:
            raise ValueError("restore requires --backup and accepts no MeSH inputs")
    else:
        if not args.year or bool(args.mesh) == bool(args.url):
            raise ValueError(
                "clean/update require --year and exactly one of --mesh or --url"
            )
        if args.operation == "clean" and (args.backup or args.translations):
            raise ValueError("clean accepts only the English MeSH input")
        if args.operation == "update" and bool(args.backup) == bool(args.translations):
            raise ValueError(
                "update requires exactly one of --backup or --translations"
            )
    if args.management_db and args.operation != "restore":
        raise ValueError("Only restore accepts --management-db")
    manifest = {
        "operation": args.operation,
        "year": args.year,
        "source_ns": args.source_ns,
        "inputs": [],
    }
    # Leave failed preparations nonempty so startup and retries cannot use partial data.
    (DATA / "preparing").touch()
    with tempfile.TemporaryDirectory(prefix="mtw-mesh-") as temporary:
        staging = Path(temporary)
        inputs = []
        if args.operation == "restore":
            inputs.append(args.backup)
        else:
            mesh = args.mesh
            if args.url:
                parsed = urlparse(args.url)
                if parsed.scheme != "https" or parsed.username or parsed.password:
                    raise ValueError("Use an HTTPS dataset URL without credentials")
                mesh = staging / Path(parsed.path).name
                if not mesh.name.lower().endswith((".nt", ".nt.gz")):
                    raise ValueError("MeSH URL must name an .nt or .nt.gz file")
                with urlopen(args.url, timeout=120) as response, mesh.open(
                    "xb"
                ) as output:
                    shutil.copyfileobj(response, output)
            inputs.append(mesh)
            if args.operation == "update":
                translation = args.translations
                if args.backup:
                    translation = staging / "translation.nt.gz"
                    run("riot", "--validate", str(args.backup))
                    extract_translation(args.backup, translation)
                inputs.append(translation)
        for index, path in enumerate(inputs):
            if not path.is_file() or not path.stat().st_size:
                raise ValueError("RDF input is missing or empty")
            checksum = fingerprint(path)
            if index == 0 and args.mesh_sha256 and checksum != args.mesh_sha256.lower():
                raise ValueError("MeSH SHA256 does not match")
            run("riot", "--validate", str(path))
            manifest["inputs"].append({"name": path.name, "sha256": checksum})
        run("tdb2.tdbloader", "--loc=/data/database", *map(str, inputs))
        run("java", "-cp", JAR, "jena.textindexer", f"--desc={CONFIG}")
        if args.operation == "update":
            # Report missing English resources without removing translation data.
            query = staging / "missing-source.rq"
            query.write_text(
                "SELECT DISTINCT ?resource WHERE { "
                "?s ?p ?o . FILTER(STRSTARTS(STR(?p), "
                "'http://www.medvik.cz/schema/mesh/vocab/#')) "
                "VALUES ?position { 0 1 } BIND(IF(?position = 0, ?s, ?o) AS ?resource) "
                f"FILTER(isIRI(?resource) && STRSTARTS(STR(?resource), {json.dumps(args.source_ns)})) "
                "FILTER NOT EXISTS { ?resource ?ep ?eo . "
                "FILTER(!STRSTARTS(STR(?ep), 'http://www.medvik.cz/schema/mesh/vocab/#')) } "
                "} ORDER BY ?resource",
                encoding="utf-8",
            )
            with (DATA / "missing-source.tsv").open("w", encoding="utf-8") as report:
                subprocess.run(
                    [
                        "tdb2.tdbquery",
                        "--loc=/data/database",
                        f"--query={query}",
                        "--results=TSV",
                    ],
                    stdout=report,
                    check=True,
                )
        if args.management_db:
            restore_management(args.management_db, args.management_name)
        (DATA / "ready.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        (DATA / "preparing").unlink()
    LOG.info(
        "Dataset prepared. Validate through Fuseki before switching the application"
    )


def set_owner(root: Path) -> None:
    """Set ownership inside a dedicated data volume or a new backup directory."""
    if not hasattr(os, "chown") or os.geteuid() != 0:
        return
    uid, gid = int(os.getenv("MTW_UID", "1000")), int(os.getenv("MTW_GID", "1000"))
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            os.chown(path, uid, gid)


def ensure(args: argparse.Namespace) -> None:
    """Prepare a new installation once; never reload an existing ready store."""
    settings = os.getenv("MTW_INSTALL_CONFIG")
    if settings:
        config = configparser.ConfigParser(interpolation=None)
        with Path(settings).open(encoding="utf-8-sig") as stream:
            config.read_file(stream)
        args.year = config.getint("appconf", "TARGET_YEAR")
        args.source_ns = config.get(
            "sparqlconf", "SOURCE_NS", fallback="http://id.nlm.nih.gov/mesh/"
        )
        filename = config.get("docker", "MESH_FILE", fallback="").strip()
        args.mesh = Path(filename) if filename else None
        args.url = (
            None
            if args.mesh
            else config.get(
                "docker",
                "MESH_URL",
                fallback="https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/mesh.nt.gz",
            )
        )
        args.mesh_sha256 = config.get("docker", "MESH_SHA256", fallback="") or None
    else:
        args.year = int(os.getenv("MTW_YEAR", "2026"))
        args.source_ns = os.getenv("MTW_SOURCE_NS", "http://id.nlm.nih.gov/mesh/")
        args.mesh = (
            Path(os.environ["MTW_MESH_FILE"]) if os.getenv("MTW_MESH_FILE") else None
        )
        args.url = None if args.mesh else os.getenv("MTW_MESH_URL")
        args.mesh_sha256 = os.getenv("MTW_MESH_SHA256") or None
    if (DATA / "ready.json").exists() and not (DATA / "preparing").exists():
        ready = json.loads((DATA / "ready.json").read_text(encoding="utf-8"))
        if settings and (
            ready.get("year") not in (None, args.year)
            or ready.get("source_ns") != args.source_ns
        ):
            raise ValueError(
                "Prepared RDF does not match the INI year or source namespace"
            )
        LOG.info("Existing dataset retained")
        return
    else:
        args.operation = "clean"
        prepare(args)
    set_owner(DATA)


def dump_gzip(command: list[str], target: Path) -> None:
    """Stream a Jena dump through gzip and propagate command failures."""
    with target.open("xb") as raw:
        try:
            with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
                with gzip.GzipFile(fileobj=raw, mode="wb") as output:
                    shutil.copyfileobj(process.stdout, output)
                if process.wait():
                    raise subprocess.CalledProcessError(process.returncode, command)
        except Exception:
            raw.close()
            target.unlink()
            raise


def backup_rdf(name: str | None) -> None:
    """Export all RDF graphs into a new host backup file while Fuseki is stopped."""
    if not (DATA / "ready.json").is_file() or (DATA / "preparing").exists():
        raise ValueError("Only a completed dataset can be backed up")
    name = name or datetime.now(timezone.utc).strftime("mesh-%Y%m%dT%H%M%S-%fZ.nq.gz")
    if Path(name).name != name or not name.endswith(".nq.gz"):
        raise ValueError("RDF backup name must be a basename ending in .nq.gz")
    directory = Path("/backups/rdf")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    dump_gzip(["tdb2.tdbdump", "--loc=/data/database"], target)
    target.chmod(0o600)
    set_owner(target)
    LOG.info("RDF backup saved: %s", name)


def backup(name: str | None, management_name: str = "mtw.db") -> None:
    """Back up a stopped installation into a portable, checksummed host folder."""
    if not (DATA / "ready.json").is_file() or (DATA / "preparing").exists():
        raise ValueError("Only a completed dataset can be backed up")
    name = name or datetime.now(timezone.utc).strftime("mtw-%Y%m%dT%H%M%S-%fZ")
    if Path(name).name != name or name in ("", ".", ".."):
        raise ValueError("Backup name must be a directory basename")
    directory = Path("/backups/sets")
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    if destination.exists():
        raise ValueError("Backup destination already exists")
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=directory) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        if Path(management_name).name != management_name:
            raise ValueError("Management filename must be a basename")
        restore_management(
            Path("/management") / management_name, "management.db", staging
        )
        for directory in ("conf", "resources"):
            source = Path("/instance") / directory
            if source.is_dir():
                if any(path.is_symlink() for path in source.rglob("*")):
                    raise ValueError(
                        "Instance backup directories must not contain symlinks"
                    )
                shutil.copytree(source, staging / "instance" / directory)
        for marker in (".docker-image.json",):
            source = Path("/instance") / marker
            if source.is_file():
                shutil.copy2(source, staging / "instance" / marker)
        dump_gzip(["tdb2.tdbdump", "--loc=/data/database"], staging / "fuseki.nq.gz")
        query = staging / "translation.rq"
        query.write_text(
            "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o "
            "FILTER STRSTARTS(STR(?p), 'http://www.medvik.cz/schema/mesh/vocab/#') }",
            encoding="utf-8",
        )
        dump_gzip(
            [
                "tdb2.tdbquery",
                "--loc=/data/database",
                f"--query={query}",
                "--results=NT",
            ],
            staging / "translation.nt.gz",
        )
        query.unlink()
        shutil.copy2(DATA / "ready.json", staging / "rdf.json")
        manifest = {
            "format": 1,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "files": {
                path.relative_to(staging).as_posix(): fingerprint(path)
                for path in staging.rglob("*")
                if path.is_file()
            },
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        for path in staging.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
        staging.chmod(0o700)
        set_owner(staging)
        # Rename only after every backup component succeeds.
        staging.rename(destination)
    LOG.info("Backup completed: %s", name)


def main() -> None:
    """Dispatch a serving or preparation operation."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(processName)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=(
            "serve",
            "ensure",
            "clean",
            "restore",
            "update",
            "backup",
            "backup-rdf",
        ),
    )
    parser.add_argument("--name", help="Unused destination directory name for a backup")
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Enable the local development administration UI",
    )
    parser.add_argument(
        "--mesh", type=Path, help="Local official English .nt[.gz] file"
    )
    parser.add_argument("--url", help="HTTPS URL for an official English .nt[.gz] file")
    parser.add_argument("--year", type=int, help="Official MeSH release year")
    parser.add_argument("--source-ns", default="http://id.nlm.nih.gov/mesh/")
    parser.add_argument("--mesh-sha256", help="Expected SHA256 of the MeSH input")
    parser.add_argument(
        "--backup", type=Path, help="Full RDF backup, including translations"
    )
    parser.add_argument(
        "--translations", type=Path, help="Previously extracted translation RDF"
    )
    parser.add_argument(
        "--management-db", type=Path, help="Consistent SQLite backup to restore"
    )
    parser.add_argument("--management-name", default="mtw.db")
    args = parser.parse_args()
    if args.ui and args.operation != "serve":
        parser.error("--ui is only supported with serve")
    try:
        # Compose can rerun completed init services while Fuseki is already running.
        # A completed installation needs no writes and must not contend with serving.
        if (
            args.operation == "ensure"
            and (DATA / "ready.json").is_file()
            and not (DATA / "preparing").exists()
        ):
            LOG.info("Existing dataset retained")
            ensure(args)
            return
        import fcntl

        lock = (DATA / ".operation.lock").open("a")
        os.set_inheritable(lock.fileno(), True)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.operation == "serve":
            if not (DATA / "ready.json").is_file() or (DATA / "preparing").exists():
                raise ValueError(
                    "Dataset is not prepared. Run clean, restore, or update first"
                )
            server_class = "org.apache.jena.fuseki.main.cmds.FusekiMainCmd"
            if args.ui:
                # Docker forwards host requests from a non-loopback container address.
                # This mode is only for Compose's host-loopback development service.
                base = DATA / "fuseki-dev"
                base.mkdir(exist_ok=True)
                security = base / "shiro.ini"
                if not security.exists():
                    security.write_text("[urls]\n/** = anon\n", encoding="utf-8")
                os.environ["FUSEKI_BASE"] = str(base)
                server_class = "org.apache.jena.fuseki.main.cmds.FusekiServerCmd"
            os.execvp(
                "java",
                [
                    "java",
                    "-cp",
                    JAR,
                    server_class,
                    f"--conf={CONFIG}",
                    "--port=3030",
                    "--ping",
                ],
            )
        if args.operation == "ensure":
            ensure(args)
        elif args.operation == "backup":
            backup(args.name, args.management_name)
        elif args.operation == "backup-rdf":
            backup_rdf(args.name)
        else:
            prepare(args)
            if os.getenv("MTW_UID"):
                set_owner(DATA)
    except (ValueError, OSError, sqlite3.Error, subprocess.CalledProcessError) as error:
        LOG.error(
            "Operation failed (%s). Check inputs and retain the previous volume",
            type(error).__name__,
        )
        if isinstance(error, ValueError):
            LOG.error("%s", error)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
