"""Management services shared by native and container commands."""

import argparse
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlparse
from urllib.request import urlopen
from mtw.process import child, java_command
from mtw.instance import InstanceManager
from mtw.config import Settings
from mtw.locking import exclusive
from mtw.splitter import getSubsetFrom

LOG = logging.getLogger("mtw.rdf")


class RdfManager:

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.DATA = settings.data_dir
        self.CONFIG = settings.assembler
        self.JAR = settings.fuseki_jar

    def run(self, *args: str) -> None:
        """Run a Jena command and stop if it fails."""
        with child(self.command(list(args))) as process:
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, args)

    def fingerprint(self, path: Path) -> str:
        """Compute a file checksum without loading the file into memory."""
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def restore_management(
        self, source: Path, name: str, directory: Path | None = None
    ) -> None:
        """Restore a consistent SQLite copy without replacing an existing file."""
        if Path(name).name != name or not name.endswith(".db"):
            raise ValueError("Management filename must be a basename ending in .db")
        target = (
            directory if directory is not None else self.settings.management_dir
        ) / name
        InstanceManager(self.settings).sqlite_copy(source, target)

    def extract_translation(self, source: Path, target: Path) -> None:
        """Use the existing MTW splitter on an N-Triples backup."""
        if not source.name.lower().endswith((".nt", ".nt.gz")):
            raise ValueError(
                "Splitting requires .nt or .nt.gz; use --translations otherwise"
            )
        with gzip.open(target, "wt", encoding="utf-8"):
            pass
        result = getSubsetFrom(str(source), str(target))
        if not result["triplesFound"]:
            raise ValueError("Backup contains no translation predicates")

    def prepare(self, args: argparse.Namespace) -> None:
        """Load a fresh store, build its index, and mark successful completion."""
        if any((path.name != ".operation.lock" for path in self.DATA.iterdir())):
            raise ValueError(
                "Destination is not empty. Select a fresh RDF data directory"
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
            if args.operation == "update" and bool(args.backup) == bool(
                args.translations
            ):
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
        (self.DATA / "preparing").touch()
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
                        self.run("riot", "--validate", str(args.backup))
                        self.extract_translation(args.backup, translation)
                    inputs.append(translation)
            for index, path in enumerate(inputs):
                if not path.is_file() or not path.stat().st_size:
                    raise ValueError("RDF input is missing or empty")
                checksum = self.fingerprint(path)
                if (
                    index == 0
                    and args.mesh_sha256
                    and (checksum != args.mesh_sha256.lower())
                ):
                    raise ValueError("MeSH SHA256 does not match")
                self.run("riot", "--validate", str(path))
                manifest["inputs"].append({"name": path.name, "sha256": checksum})
            self.write_assembler()
            self.run(
                "tdb2.tdbloader", f'--loc={self.DATA / "database"}', *map(str, inputs)
            )
            self.run(
                "java",
                "-cp",
                str(self.JAR),
                "jena.textindexer",
                f"--desc={self.CONFIG}",
            )
            if args.operation == "update":
                query = staging / "missing-source.rq"
                query.write_text(
                    f"SELECT DISTINCT ?resource WHERE {{ ?s ?p ?o . FILTER(STRSTARTS(STR(?p), 'http://www.medvik.cz/schema/mesh/vocab/#')) VALUES ?position {{ 0 1 }} BIND(IF(?position = 0, ?s, ?o) AS ?resource) FILTER(isIRI(?resource) && STRSTARTS(STR(?resource), {json.dumps(args.source_ns)})) FILTER NOT EXISTS {{ ?resource ?ep ?eo . FILTER(!STRSTARTS(STR(?ep), 'http://www.medvik.cz/schema/mesh/vocab/#')) }} }} ORDER BY ?resource",
                    encoding="utf-8",
                )
                with (self.DATA / "missing-source.tsv").open(
                    "w", encoding="utf-8"
                ) as report:
                    with child(
                        self.command(
                            [
                                "tdb2.tdbquery",
                                f'--loc={self.DATA / "database"}',
                                f"--query={query}",
                                "--results=TSV",
                            ]
                        ),
                        stdout=report,
                    ) as process:
                        if process.wait():
                            raise subprocess.CalledProcessError(
                                process.returncode, "tdbquery"
                            )
            if args.management_db:
                self.restore_management(args.management_db, args.management_name)
            (self.DATA / "ready.json").write_text(
                json.dumps(manifest, indent=2), encoding="utf-8"
            )
            (self.DATA / "preparing").unlink()
        LOG.info(
            "Dataset prepared. Validate through Fuseki before switching the application"
        )

    def set_owner(self, root: Path) -> None:
        """Set ownership inside a dedicated data volume or a new backup directory."""
        if not os.getenv("MTW_UID") or not hasattr(os, "chown") or os.geteuid() != 0:
            return
        uid, gid = (
            int(os.getenv("MTW_UID", "1000")),
            int(os.getenv("MTW_GID", "1000")),
        )
        for path in [root, *root.rglob("*")]:
            if not path.is_symlink():
                os.chown(path, uid, gid)

    def ensure(self, args: argparse.Namespace) -> None:
        """Prepare a new installation once; never reload an existing ready store."""
        if (self.DATA / "ready.json").exists() and (
            not (self.DATA / "preparing").exists()
        ):
            ready = json.loads((self.DATA / "ready.json").read_text(encoding="utf-8"))
            if (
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
            self.prepare(args)
        self.set_owner(self.DATA)

    def dump_gzip(self, command: list[str], target: Path) -> None:
        """Stream a Jena dump through gzip and propagate command failures."""
        with target.open("xb") as raw:
            try:
                with child(self.command(command), stdout=subprocess.PIPE) as process:
                    with gzip.GzipFile(fileobj=raw, mode="wb") as output:
                        shutil.copyfileobj(process.stdout, output)
                    if process.wait():
                        raise subprocess.CalledProcessError(process.returncode, command)
            except BaseException:
                raw.close()
                target.unlink()
                raise

    def backup_rdf(self, name: str | None) -> None:
        """Export all RDF graphs into a new host backup file while Fuseki is stopped."""
        if (
            not (self.DATA / "ready.json").is_file()
            or (self.DATA / "preparing").exists()
        ):
            raise ValueError("Only a completed dataset can be backed up")
        name = name or datetime.now(timezone.utc).strftime(
            "mesh-%Y%m%dT%H%M%S-%fZ.nq.gz"
        )
        if Path(name).name != name or not name.endswith(".nq.gz"):
            raise ValueError("RDF backup name must be a basename ending in .nq.gz")
        directory = self.settings.backup_dir / "rdf"
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / name
        self.dump_gzip(["tdb2.tdbdump", f'--loc={self.DATA / "database"}'], target)
        target.chmod(384)
        self.set_owner(target)
        LOG.info("RDF backup saved: %s", name)

    def backup(self, name: str | None, management_name: str = "mtw.db") -> None:
        """Back up a stopped installation into a portable, checksummed host folder."""
        if (
            not (self.DATA / "ready.json").is_file()
            or (self.DATA / "preparing").exists()
        ):
            raise ValueError("Only a completed dataset can be backed up")
        name = name or datetime.now(timezone.utc).strftime("mtw-%Y%m%dT%H%M%S-%fZ")
        if Path(name).name != name or name in ("", ".", ".."):
            raise ValueError("Backup name must be a directory basename")
        directory = self.settings.backup_dir / "sets"
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / name
        if destination.exists():
            raise ValueError("Backup destination already exists")
        with tempfile.TemporaryDirectory(
            prefix=".pending-", dir=directory
        ) as temporary:
            staging = Path(temporary) / "bundle"
            staging.mkdir()
            if Path(management_name).name != management_name:
                raise ValueError("Management filename must be a basename")
            self.restore_management(
                self.settings.management_dir / management_name, "management.db", staging
            )
            for directory in ("conf", "resources"):
                source = self.settings.instance_dir / directory
                if source.is_dir():
                    if any((path.is_symlink() for path in source.rglob("*"))):
                        raise ValueError(
                            "Instance backup directories must not contain symlinks"
                        )
                    shutil.copytree(source, staging / "instance" / directory)
            for marker in (".docker-image.json",):
                source = self.settings.instance_dir / marker
                if source.is_file():
                    shutil.copy2(source, staging / "instance" / marker)
            self.dump_gzip(
                ["tdb2.tdbdump", f'--loc={self.DATA / "database"}'],
                staging / "fuseki.nq.gz",
            )
            query = staging / "translation.rq"
            query.write_text(
                "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o FILTER STRSTARTS(STR(?p), 'http://www.medvik.cz/schema/mesh/vocab/#') }",
                encoding="utf-8",
            )
            self.dump_gzip(
                [
                    "tdb2.tdbquery",
                    f'--loc={self.DATA / "database"}',
                    f"--query={query}",
                    "--results=NT",
                ],
                staging / "translation.nt.gz",
            )
            query.unlink()
            shutil.copy2(self.DATA / "ready.json", staging / "rdf.json")
            manifest = {
                "format": 1,
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "files": {
                    path.relative_to(staging).as_posix(): self.fingerprint(path)
                    for path in staging.rglob("*")
                    if path.is_file()
                },
            }
            (staging / "manifest.json").write_text(
                json.dumps(manifest, indent=2), encoding="utf-8"
            )
            for path in staging.rglob("*"):
                path.chmod(448 if path.is_dir() else 384)
            staging.chmod(448)
            self.set_owner(staging)
            with exclusive(destination.parent / ".publish.lock"):
                if destination.exists():
                    raise ValueError("Backup destination already exists")
                staging.rename(destination)
        LOG.info("Backup completed: %s", name)

    def command(self, arguments: list[str]) -> list[str]:
        """Resolve a portable Java invocation for an existing Jena operation."""
        return (
            java_command(
                arguments[0], self.settings.java, self.settings.jena_home, self.JAR
            )
            + arguments[1:]
        )

    def write_assembler(self) -> None:
        """Preserve the shipped analyzer configuration with resolved storage paths."""
        import re

        text = self.CONFIG.read_text(encoding="utf-8")
        for predicate, path in (
            ("tdb2:location", self.DATA / "database"),
            ("text:directory", self.DATA / "index"),
        ):
            text, count = re.subn(
                predicate + r'\s+"[^"\n]*"',
                lambda match: predicate
                + " "
                + json.dumps(path.as_posix(), ensure_ascii=False),
                text,
            )
            if count != 1:
                raise ValueError(
                    "Assembler must define one database and one index location"
                )
        self.CONFIG = self.DATA / "assembler.ttl"
        self.CONFIG.write_text(text, encoding="utf-8")

    def serve(self, ui: bool = False, port: int = 3030) -> None:
        """Serve a completed store while the caller retains its exclusive lock."""
        if (
            not (self.DATA / "ready.json").is_file()
            or (self.DATA / "preparing").exists()
        ):
            raise ValueError(
                "Dataset is not prepared. Run clean, restore, or update first"
            )
        self.write_assembler()
        server_class = "org.apache.jena.fuseki.main.cmds.FusekiMainCmd"
        if ui:
            base = self.DATA / "fuseki-dev"
            base.mkdir(exist_ok=True)
            security = base / "shiro.ini"
            if not security.exists():
                security.write_text("[urls]\n/** = anon\n", encoding="utf-8")
            os.environ["FUSEKI_BASE"] = str(base)
            server_class = "org.apache.jena.fuseki.main.cmds.FusekiServerCmd"
        self.run(
            "java",
            "-cp",
            str(self.JAR),
            server_class,
            f"--conf={self.CONFIG}",
            f"--port={port}",
            "--ping",
        )
