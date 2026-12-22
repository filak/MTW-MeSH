"""Management services shared by native and container commands."""

import argparse
import csv
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from mtw.process import child, gzip_output, java_command
from mtw.instance import InstanceManager
from mtw.config import Settings
from mtw.files import staged
from mtw.locking import exclusive
from mtw.splitter import getSubsetFrom
from mtw.rdf_io import prepare_ntriples
from mtw.progress import progress
from mtw.namespaces import normalize_mesh
from mtw.extract_deleted import extract_deleted, process_file
from shared.term_lookup import DEFAULTS, FIELDS, TermLookup, render_query
from shared.utils import getCharMap, readDataTsv

LOG = logging.getLogger("mtw.rdf")


class RdfManager:

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.DATA = settings.data_dir
        self.CONFIG = settings.assembler
        self.JAR = settings.fuseki_home / "fuseki-server.jar"

    def run(self, *args: str, env: dict[str, str] | None = None) -> None:
        """Run a Jena command and stop if it fails."""
        with self._child(list(args), env=env) as process:
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, args)

    def _child(self, arguments: list[str], *, env=None, **kwargs):
        environment = os.environ.copy() if env is None else env.copy()
        base = Path(
            environment["FUSEKI_BASE"]
            if env is not None and "FUSEKI_BASE" in environment
            else self.settings.fuseki_base or Path.cwd()
        ).resolve()
        base.mkdir(parents=True, exist_ok=True)
        environment["FUSEKI_BASE"] = str(base)
        return child(self.command(arguments), cwd=base, env=environment, **kwargs)

    @property
    def database_dir(self) -> Path:
        """Return the selected TDB2 directory."""
        return self.DATA

    @property
    def index_dir(self) -> Path:
        """Return the selected Lucene directory."""
        if self.settings.index_dir is None:
            raise ValueError(
                "Select an RDF command to resolve the assembler text index"
            )
        return self.settings.index_dir

    def _existing_standalone_store(self) -> bool:
        return self.database_dir.is_dir() and any(
            path.is_dir() and re.fullmatch(r"Data-[0-9]+", path.name)
            for path in self.database_dir.iterdir()
        )

    def _require_storage(self) -> None:
        LOG.info(
            "Triplestore: %s; text index: %s; assembler: %s",
            self.database_dir,
            self.index_dir,
            self.CONFIG,
        )
        if (self.DATA / "preparing").exists():
            raise ValueError(
                f"RDF preparation is incomplete: {self.DATA}. "
                "A preparing marker exists. Retain the directory for recovery"
            )
        if self._existing_standalone_store():
            if not (self.DATA / "ready.json").is_file():
                LOG.info(
                    "Using an existing standalone TDB2 store without CLI preparation metadata"
                )
            return
        raise ValueError(
            f"No existing TDB2 triplestore found at {self.database_dir}. "
            "Check tdb2:location in the selected assembler and FUSEKI_BASE. "
            "Use --assembler FILE to select another assembler. "
            "Use clean, restore, or update to prepare unused storage"
        )

    def fingerprint(self, path: Path) -> str:
        """Compute a file checksum without loading the file into memory."""
        with (
            progress(LOG, f"Computing RDF checksum: {path}"),
            path.open("rb") as stream,
        ):
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def translation_lookup(self) -> TermLookup:
        """Resolve the derived lookup independently of the management backend."""
        config = {
            key: self.settings.value(key, default, section="sparqlconf")
            for key, default in dict(DEFAULTS, TARGET_LANG="", TARGET_NS="").items()
        }
        if not config["TARGET_LANG"] or not config["TARGET_NS"]:
            raise ValueError(
                "Translation lookup requires TARGET_LANG and TARGET_NS in [sparqlconf]"
            )
        filename = self.settings.config.get(
            "appconf", "CHAR_NORM_FILE", fallback="norm_chars_table.tsv.txt"
        )
        config["CHAR_NORM_MAP"] = getCharMap(
            readDataTsv(str(self.settings.instance_dir / "conf" / filename))
        )
        return TermLookup(self.settings.instance_dir, config)

    def rebuild_term_lookup(
        self, generation: str | None = None, preparing: bool = False
    ) -> None:
        """Recreate the lookup from the loaded default graph with Jena offline."""
        if not preparing:
            self._require_storage()
        lookup = self.translation_lookup()
        with lookup.locked():
            generation = lookup.invalidate(generation)
        with (
            progress(LOG, "Rebuilding translation lookup"),
            tempfile.TemporaryDirectory(prefix="mtw-term-lookup-") as temporary,
        ):
            query = Path(temporary) / "terms.rq"
            output = Path(temporary) / "terms.csv"
            query.write_text(render_query(lookup.config), encoding="utf-8")
            with output.open("w", encoding="utf-8", newline="") as stream:
                with self._child(
                    [
                        "tdb2.tdbquery",
                        f"--loc={self.database_dir}",
                        f"--query={query}",
                        "--results=CSV",
                    ],
                    stdout=stream,
                ) as process:
                    if process.wait():
                        raise subprocess.CalledProcessError(
                            process.returncode, "tdbquery"
                        )
            with output.open(encoding="utf-8", newline="") as stream:
                rows = csv.DictReader(stream)
                if tuple(rows.fieldnames or ()) != FIELDS:
                    raise ValueError("Invalid translation lookup query output")
                lookup.rebuild(rows, generation)
        with progress(LOG, "Writing translation duplicate report"):
            duplicates = lookup.duplicate_count()
            report = lookup.write_duplicate_report()
        self.set_owner(lookup.directory)
        LOG.info("Translation lookup rebuilt for descriptors and qualifiers")
        LOG.info("Translation duplicate report saved: %s", report)
        if duplicates:
            LOG.warning(
                "Translation lookup contains %s existing duplicate label groups; translations were retained",
                duplicates,
            )

    def restore_management(
        self, source: Path, name: str, directory: Path | None = None
    ) -> None:
        """Restore a consistent SQLite copy without replacing an existing file."""
        if Path(name).name != name or not name.endswith(".db"):
            raise ValueError("Management filename must be a basename ending in .db")
        target = (
            directory if directory is not None else self.settings.management_dir
        ) / name
        InstanceManager(self.settings).sqlite_copy(source, target, require_current=True)
        if hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(
                target,
                int(os.getenv("MTW_UID", "1000")),
                int(os.getenv("MTW_GID", "1000")),
            )

    def extract_translation(self, source: Path, target: Path) -> None:
        """Extract translations from N-Quads, N-Triples, or Turtle backups."""
        if target.exists():
            raise FileExistsError(target)
        with tempfile.TemporaryDirectory(prefix="mtw-translations-") as temporary:
            prepared = prepare_ntriples(
                source, Path(temporary) / "backup.nt.gz", self.run, self.dump_gzip
            )
            with progress(LOG, f"Extracting RDF translation predicates: {source}"):
                self._extract_ntriples(prepared, target)

    def _extract_ntriples(self, source: Path, target: Path) -> None:
        raw = target.open("xb")
        try:
            with raw, gzip.open(raw, "wt", encoding="utf-8"):
                pass
            result = getSubsetFrom(str(source), str(target))
            if not result["triplesFound"]:
                raise ValueError("Backup contains no translation predicates")
        except BaseException:
            target.unlink()
            raise

    def turtle_to_ntriples(self, source: Path, target: Path) -> None:
        """Stream a Turtle graph to gzip N-Triples with the installed Jena tools."""
        self.dump_gzip(["riot", "--output=NT", str(source)], target)

    def _retain_failed_preparation(self) -> None:
        marker = self.DATA / "preparing"
        ready = self.DATA / "ready.json"
        if (
            not marker.is_file()
            or marker.is_symlink()
            or ready.exists()
            or ready.is_symlink()
        ):
            raise ValueError(
                "--retry requires an incomplete RDF preparation with a preparing "
                "marker and no ready.json. Existing datasets are retained"
            )
        if self.DATA.is_symlink() or self.index_dir.is_symlink():
            raise ValueError("--retry does not accept symbolic links as storage roots")
        retained = Path(
            tempfile.mkdtemp(prefix=self.DATA.name + ".failed-", dir=self.DATA.parent)
        )
        LOG.warning("Retaining failed triplestore files in %s", retained)
        # Keep the locked inode and failure marker in place until all moves succeed.
        for path in self.DATA.iterdir():
            if path.name not in {".operation.lock", "preparing"}:
                path.rename(retained / path.name)
        if self.index_dir.exists() and any(self.index_dir.iterdir()):
            retained_index = Path(
                tempfile.mkdtemp(
                    prefix=self.index_dir.name + ".failed-", dir=self.index_dir.parent
                )
            )
            LOG.warning("Retaining failed text index files in %s", retained_index)
            for path in self.index_dir.iterdir():
                path.rename(retained_index / path.name)
        marker.rename(retained / marker.name)

    def prepare(self, args: argparse.Namespace) -> None:
        """Load a fresh store, build its index, and mark successful completion."""
        LOG.info("Triplestore: %s; text index: %s", self.database_dir, self.index_dir)
        if getattr(args, "retry", False):
            self._retain_failed_preparation()
        elif (self.DATA / "preparing").exists():
            raise ValueError(
                "RDF preparation is incomplete. Correct the failure and repeat "
                f"rdf {args.operation} with --retry to retain failed files and restart "
                "in the same storage"
            )
        if any((path.name != ".operation.lock" for path in self.DATA.iterdir())):
            raise ValueError(
                "Triplestore destination is not empty. "
                "For Docker, set MTW_DATA_VOLUME to an unused volume name and retry. "
                "Retain the previous volume for recovery. "
                "For native installations, stop all services, retain a full backup, "
                "then clear the configured "
                "triplestore directory. Keep SPARQL_DATASET and the assembler paths unchanged"
            )
        if self.index_dir.exists() and any(self.index_dir.iterdir()):
            raise ValueError(
                "Index destination is not empty. "
                "For Docker, set MTW_DATA_VOLUME to an unused volume name and retry. "
                "Retain the previous volume for recovery. "
                "For native installations, stop all services, retain a full "
                "backup, then clear the configured text index directory. "
                "Keep SPARQL_DATASET and the assembler paths unchanged"
            )
        inactive = getattr(args, "inactive", None)
        if inactive is not None and (
            args.operation != "update" or not args.translations or args.backup
        ):
            raise ValueError("--inactive requires update with --translations")
        if args.operation == "restore":
            if not args.backup or args.mesh or args.translations:
                raise ValueError("restore requires --backup and accepts no MeSH inputs")
        else:
            if not args.year or not args.mesh:
                raise ValueError(
                    "clean/update require a year and a local MeSH file (--mesh or MESH_FILE)"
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
        deleted = getattr(args, "deleted", None)
        if deleted is not None:
            if args.operation != "update" or not args.backup:
                raise ValueError("--deleted requires update with --backup")
            process_file(deleted)
        if args.management_db:
            InstanceManager(self.settings).validate_restore_source(args.management_db)
        manifest = {
            "operation": args.operation,
            "year": args.year,
            "source_ns": args.source_ns,
            "inputs": [],
        }
        (self.DATA / "preparing").touch()
        lookup = self.translation_lookup()
        with lookup.locked():
            manifest["generation"] = lookup.invalidate()
        with tempfile.TemporaryDirectory(prefix="mtw-mesh-") as temporary:
            staging = Path(temporary)
            inputs = []
            prepared_backup = None
            if args.operation == "restore":
                inputs.append(args.backup)
            else:
                inputs.append(args.mesh)
                if args.operation == "update":
                    translation = args.translations
                    if args.backup:
                        translation = staging / "translation.nt.gz"
                        prepared_backup = prepare_ntriples(
                            args.backup,
                            staging / "backup.nt.gz",
                            self.run,
                            self.dump_gzip,
                        )
                        LOG.info("Extracting translations from the backup...")
                        with progress(
                            LOG, f"Extracting RDF translation predicates: {args.backup}"
                        ):
                            self._extract_ntriples(prepared_backup, translation)
                        LOG.info("Translation extraction completed")
                    inputs.append(translation)
                    if inactive is not None:
                        inputs.append(inactive)
            for index, path in enumerate(inputs):
                if not path.is_file() or not path.stat().st_size:
                    raise ValueError("RDF input is missing or empty")
                original = (
                    args.backup
                    if args.operation == "update" and args.backup and index == 1
                    else path
                )
                checksum = self.fingerprint(original)
                manifest["inputs"].append({"name": original.name, "sha256": checksum})
                prepared = prepare_ntriples(
                    path, staging / f"input-{index}.nt.gz", self.run, self.dump_gzip
                )
                inputs[index] = prepared
                if (index == 0 or path == inactive) and args.operation in {
                    "clean",
                    "update",
                }:
                    with progress(LOG, "Checking and normalizing MeSH namespaces"):
                        inputs[index] = normalize_mesh(
                            prepared, staging / f"source-{index}-unversioned.nt.gz"
                        )
                    if inputs[index] != prepared:
                        LOG.info("Normalized versioned MeSH namespaces for loading")
                        with progress(LOG, "Validating normalized RDF"):
                            self.run("riot", "--validate", str(inputs[index]))
            if prepared_backup is not None:
                supplement = staging / "mesh_inactive_backup.nt"
                summary = {}
                with progress(LOG, "Recovering inactive MeSH records from backup"):
                    count = extract_deleted(
                        prepared_backup,
                        deleted,
                        supplement,
                        current_source=inputs[0],
                        stats=summary,
                    )
                manifest["inactive_backup"] = summary
                if deleted is not None:
                    manifest["inputs"].append(
                        {"name": deleted.name, "sha256": self.fingerprint(deleted)}
                    )
                if count:
                    with progress(LOG, "Validating inactive backup supplement"):
                        self.run("riot", "--validate", str(supplement))
                    inputs.append(supplement)
            with progress(LOG, f"Loading RDF into triplestore: {self.database_dir}"):
                self.run(
                    "tdb2.tdbloader", f"--loc={self.database_dir}", *map(str, inputs)
                )
            with progress(LOG, f"Building RDF text index: {self.index_dir}"):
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
                with (
                    progress(LOG, "Checking translation source references"),
                    (self.DATA / "missing-source.tsv").open(
                        "w", encoding="utf-8"
                    ) as report,
                ):
                    with self._child(
                        [
                            "tdb2.tdbquery",
                            f"--loc={self.database_dir}",
                            f"--query={query}",
                            "--results=TSV",
                        ],
                        stdout=report,
                    ) as process:
                        if process.wait():
                            raise subprocess.CalledProcessError(
                                process.returncode, "tdbquery"
                            )
            if args.management_db:
                self.restore_management(args.management_db, args.management_name)
            self.rebuild_term_lookup(manifest["generation"], preparing=True)
            with staged(self.DATA / "ready.json") as pending:
                pending.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            (self.DATA / "preparing").unlink()
        LOG.info(
            "Dataset prepared. Start Fuseki, the MTW app, and the worker. "
            "Check dataset access, tree browsing, and English and translated search "
            "before allowing users to edit."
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
        if (self.DATA / "ready.json").is_file():
            self._require_storage()
        if (
            not (self.DATA / "ready.json").is_file()
            and self._existing_standalone_store()
        ):
            raise ValueError(
                "The existing standalone store has no CLI year or source-namespace metadata. "
                "Use rdf serve or rdf backup. ensure cannot verify a matching dataset"
            )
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
        self.set_owner(self.settings.fuseki_base)

    def dump_gzip(self, command: list[str], target: Path) -> None:
        """Stream a Jena dump through gzip and propagate command failures."""
        if command[0] == "riot":
            gzip_output(command, target, self._child)
        else:
            with progress(LOG, f"Exporting RDF: {target}"):
                gzip_output(command, target, self._child)

    def backup_rdf(self, name: str | None) -> None:
        """Export all RDF graphs into a new host backup file while Fuseki is stopped."""
        self._require_storage()
        dataset = self.settings.value("SPARQL_DATASET", "mesh", "sparqlconf")
        name = name or (
            f"{dataset}_"
            + datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S.nq.gz")
        )
        if Path(name).name != name or not name.endswith(".nq.gz"):
            raise ValueError("RDF backup name must be a basename ending in .nq.gz")
        directory = self.settings.backup_dir / "rdf"
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / name
        self.dump_gzip(["tdb2.tdbdump", f"--loc={self.database_dir}"], target)
        target.chmod(384)
        self.set_owner(target)
        LOG.info("RDF backup saved: %s", name)

    def backup(self, name: str | None, management_name: str = "mtw.db") -> None:
        """Back up a stopped installation into a portable, checksummed host folder."""
        self._require_storage()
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
                ["tdb2.tdbdump", f"--loc={self.database_dir}"],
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
                    f"--loc={self.database_dir}",
                    f"--query={query}",
                    "--results=NT",
                ],
                staging / "translation.nt.gz",
            )
            query.unlink()
            if (self.DATA / "ready.json").is_file():
                shutil.copy2(self.DATA / "ready.json", staging / "rdf.json")
            else:
                (staging / "rdf.json").write_text(
                    json.dumps(
                        {
                            "operation": "standalone",
                            "year": None,
                            "source_ns": None,
                            "inputs": [],
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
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
                arguments[0],
                self.settings.java,
                self.settings.jena_home,
                self.settings.java_options,
            )
            + arguments[1:]
        )

    def write_assembler(self, *, runtime: Path) -> None:
        """Write a derived UI assembler while preserving the maintained source."""
        from rdflib import Graph, Literal, URIRef

        graph = Graph().parse(self.settings.assembler, format="turtle")
        for predicate, path in (
            ("http://jena.apache.org/2016/tdb#location", self.database_dir),
            ("http://jena.apache.org/text#directory", self.index_dir),
        ):
            subjects = list(graph.subjects(URIRef(predicate), None))
            if len(subjects) != 1:
                raise ValueError(
                    "Assembler must define one triplestore and one text index location"
                )
            graph.set((subjects[0], URIRef(predicate), Literal(path.as_posix())))
        graph.serialize(destination=runtime, format="turtle")
        self.CONFIG = runtime

    def serve(self, ui: bool = False, port: int = 3030) -> None:
        """Serve a completed store while the caller retains its exclusive lock."""
        self._require_storage()
        if not (self.index_dir.is_dir() and any(self.index_dir.glob("segments_*"))):
            raise ValueError(
                f"No existing Lucene index found at {self.index_dir}. "
                "Check text:directory in the selected assembler. "
                "Build the text index before serving the dataset"
            )
        server_class = "org.apache.jena.fuseki.main.cmds.FusekiMainCmd"
        environment = os.environ.copy()
        if self.settings.fuseki_base is not None:
            environment["FUSEKI_BASE"] = str(self.settings.fuseki_base)
        if ui:
            base = (
                self.settings.fuseki_base / "mtw-dev"
                if self.settings.fuseki_base is not None
                else self.DATA / "fuseki-dev"
            )
            base.mkdir(parents=True, exist_ok=True)
            security = base / "shiro.ini"
            if not security.exists():
                security.write_text("[urls]\n/** = anon\n", encoding="utf-8")
            environment["FUSEKI_BASE"] = str(base)
            self.write_assembler(runtime=base / "assembler.ttl")
            server_class = "org.apache.jena.fuseki.main.cmds.FusekiServerCmd"
        self.run(
            "java",
            "-cp",
            str(self.JAR),
            server_class,
            f"--conf={self.CONFIG}",
            f"--port={port}",
            "--ping",
            env=environment,
        )
