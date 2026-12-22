"""Validate RDF with RIOT and prepare streamed N-Triples for MTW operations."""

from collections.abc import Callable
from dataclasses import dataclass
import gzip
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import TextIO

from rdflib import Dataset, Graph
from rdflib.plugins.serializers.nt import _nt_row
from rdflib.store import Store
from rdflib.term import Identifier

from mtw.process import child, gzip_output, java_command, java_runtime
from mtw.progress import progress

LOG = logging.getLogger("mtw.rdf_io")

Triple = tuple[Identifier, Identifier, Identifier]


def rdf_syntax(path: Path) -> str:
    """Identify the serialization independently of gzip compression."""
    syntax = Path(path.name.lower().removesuffix(".gz")).suffix
    if syntax not in {".nt", ".ttl", ".nq"}:
        raise ValueError("Supported RDF inputs: .nt, .ttl, .nq, and their .gz variants")
    return syntax


class _Writer(Store):
    context_aware = True
    graph_aware = True

    def __init__(self, output: TextIO, transform: Callable[[Triple], Triple | None]):
        super().__init__()
        self.output = output
        self.transform = transform
        self.read = self.written = 0

    def add(self, triple: Triple, context: Graph, quoted: bool = False) -> None:
        self.read += 1
        triple = self.transform(triple)
        if triple is not None:
            self.output.write(_nt_row(triple))
            self.written += 1

    def add_graph(self, graph: Graph) -> None:
        pass

    def remove_graph(self, graph: Graph) -> None:
        pass


def write_triples(
    source: Path,
    output: TextIO,
    transform: Callable[[Triple], Triple | None] = lambda triple: triple,
    *,
    syntax: str = "nt",
) -> dict[str, int]:
    """Parse statements into a writer without retaining a graph in memory."""
    store = _Writer(output, transform)
    opener = gzip.open if source.name.lower().endswith(".gz") else open
    with opener(source, "rb") as stream:
        graph = Dataset(store=store) if syntax == "nquads" else Graph(store=store)
        graph.parse(source=stream, format=syntax)
    LOG.info("RDF statements processed: %s; written: %s", store.read, store.written)
    return {"triplesCount": store.read, "triplesFound": store.written}


def prepare_ntriples(
    source: Path,
    target: Path,
    run: Callable[..., None],
    dump_gzip: Callable[[list[str], Path], None],
    *,
    base: str | None = None,
) -> Path:
    """Validate usable NT inputs or convert TTL/NQ into temporary gzip NT."""
    source = Path(source).resolve()
    syntax = rdf_syntax(source)
    if not source.is_file() or not source.stat().st_size:
        raise ValueError(f"RDF input is missing or empty: {source}")
    compression = ".gz" if source.name.lower().endswith(".gz") else ""
    if not source.name.endswith(syntax + compression):
        # Jena's gzip and syntax detection is case-sensitive. Keep the original.
        with tempfile.TemporaryDirectory(
            prefix=".mtw-case-", dir=target.parent
        ) as temp:
            canonical = Path(temp) / ("input" + syntax + compression)
            with progress(LOG, f"Preparing RDF filename for Jena: {source}"):
                shutil.copyfile(source, canonical)
            prepared = prepare_ntriples(
                canonical, target, run, dump_gzip, base=base or source.as_uri()
            )
            if prepared == canonical:
                with (
                    progress(LOG, f"Writing prepared N-Triples: {target}"),
                    target.open("xb") as raw,
                ):
                    try:
                        if compression:
                            with canonical.open("rb") as stream:
                                shutil.copyfileobj(stream, raw)
                        else:
                            with (
                                canonical.open("rb") as stream,
                                gzip.open(raw, "wb") as output,
                            ):
                                shutil.copyfileobj(stream, output)
                    except BaseException:
                        raw.close()
                        target.unlink()
                        raise
            return target
    if syntax == ".nt":
        with progress(LOG, f"Validating RDF: {source}"):
            run("riot", "--validate", str(source))
        return source
    if syntax == ".ttl":
        with progress(LOG, f"Converting RDF to N-Triples and validating: {source}"):
            dump_gzip(
                [
                    "riot",
                    "--output=NT",
                    "--strict",
                    f"--base={base or source.as_uri()}",
                    str(source),
                ],
                target,
            )
        return target
    # RIOT's NT writer ignores named quads. Normalize to NQ first, then flatten.
    with tempfile.TemporaryDirectory(prefix=".mtw-quads-", dir=target.parent) as temp:
        quads = Path(temp) / "validated.nq.gz"
        with progress(LOG, f"Converting RDF to N-Quads and validating: {source}"):
            dump_gzip(
                [
                    "riot",
                    "--output=NQ",
                    "--strict",
                    f"--base={base or source.as_uri()}",
                    str(source),
                ],
                quads,
            )
        with (
            progress(LOG, f"Flattening RDF graphs to N-Triples: {source}"),
            target.open("xb") as raw,
        ):
            try:
                with gzip.open(raw, "wt", encoding="utf-8") as output:
                    write_triples(quads, output, syntax="nquads")
            except BaseException:
                raw.close()
                target.unlink()
                raise
    return target


@dataclass
class Riot:
    """Jena commands for standalone tools, independent of instance configuration."""

    java: str
    jena_home: Path
    java_options: tuple[str, ...] = ()

    @classmethod
    def from_options(
        cls,
        java: str | None = None,
        jena_home: str | Path | None = None,
        java_options: str | None = None,
    ) -> "Riot":
        executable, options = java_runtime(java, java_options)
        return cls(
            executable,
            Path(jena_home or os.getenv("JENA_HOME") or "jena").resolve(),
            options,
        )

    def _child(self, command: list[str], **kwargs):
        return child(
            java_command(command[0], self.java, self.jena_home, self.java_options)
            + command[1:],
            **kwargs,
        )

    def run(self, *command: str) -> None:
        """Validate an RDF file and propagate Java failures."""
        with self._child(list(command)) as process:
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, command)

    def dump_gzip(self, command: list[str], target: Path) -> None:
        """Convert RIOT output without retaining the document in memory."""
        gzip_output(command, target, self._child)
