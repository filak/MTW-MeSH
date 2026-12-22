from collections.abc import Iterator
import csv
import gzip
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

from rdflib import Graph, Literal, URIRef
from rdflib.plugins.serializers.nt import _nt_row
from rdflib.term import Identifier
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

base_uri = "http://id.nlm.nih.gov/mesh/"
ACTIVE = URIRef(base_uri + "vocab#active")
LINKS = {
    URIRef(base_uri + "vocab#" + name)
    for name in ("preferredConcept", "concept", "preferredTerm", "term")
}
LOG = logging.getLogger("mtw.extract_deleted")


def process_file(filename: str | Path) -> tuple[set[str], dict[str, set[str]]]:
    identifiers = set()
    eng_terms = {}
    with Path(filename).open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        required = {"Language", "DescriptorUI", "ConceptUI", "String"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(
                "The deletion report must contain: " + ", ".join(sorted(required))
            )
        for row in reader:
            if any(row[key] is None for key in required):
                raise ValueError("The deletion report contains an incomplete row")
            if row["Language"] != "ENG":
                continue
            for key in ("DescriptorUI", "ConceptUI"):
                if row[key]:
                    identifiers.add(row[key])
            if row["DescriptorUI"]:
                eng_terms.setdefault(row["DescriptorUI"], set()).add(row["String"])
    return identifiers, eng_terms


def query_rdf_stream(
    rdf_file: str | Path, identifiers: set[str]
) -> Iterator[tuple[str, URIRef, URIRef, Identifier]]:
    """Scan once and parse only selected subjects and supported predicates."""
    if not identifiers:
        return
    yield from _scan_rdf(rdf_file, identifiers)


def _scan_rdf(
    rdf_file: str | Path,
    identifiers: set[str] | None = None,
    predicates: set[URIRef] | None = None,
) -> Iterator[tuple[str, URIRef, URIRef, Identifier]]:
    subjects = (
        {f"<{base_uri}{identifier}>" for identifier in identifiers}
        if identifiers is not None
        else None
    )
    selected_predicates = (
        {predicate.n3() for predicate in predicates} if predicates else None
    )
    predicate_prefixes = (f"<{base_uri}", "<http://www.w3.org/")
    opener = gzip.open if str(rdf_file).lower().endswith(".gz") else open
    with logging_redirect_tqdm(), opener(rdf_file, "rt", encoding="utf-8") as f:
        for line in tqdm(
            f,
            desc="Processing RDF lines",
            unit="line",
            ascii=True,
            dynamic_ncols=True,
            disable=None,
        ):
            parts = line.split(None, 1)
            if not parts:
                continue
            if subjects is not None and parts[0] not in subjects:
                continue
            if subjects is None and not parts[0].startswith("<" + base_uri):
                continue
            remainder = parts[1].split(None, 1) if len(parts) == 2 else []
            if not remainder or not remainder[0].startswith(predicate_prefixes):
                continue
            if (
                selected_predicates is not None
                and remainder[0] not in selected_predicates
            ):
                continue
            graph = Graph().parse(data=line, format="nt")
            if len(graph) != 1:
                raise ValueError("Expected one N-Triples statement per selected line.")
            subject, predicate, obj = next(iter(graph))
            yield line, subject, predicate, obj


def extract_deleted(
    rdf_file: str | Path,
    deleted_file: str | Path | None,
    output_file: str | Path,
    *,
    current_source: str | Path | None = None,
    stats: dict[str, int] | None = None,
) -> int:
    """Retain inactive backup records and optional reported deletions atomically.

    Inputs are prepared N-Triples. Keep only selected identifiers in memory.
    Follow descriptor/concept/term links, not arbitrary MeSH relationships.
    The current source owns subjects it contains; conflicting active flags fail.
    """
    output_file = Path(output_file)
    inputs = [rdf_file, deleted_file, current_source]
    if output_file.resolve() in {
        Path(path).resolve() for path in inputs if path is not None
    }:
        raise ValueError(
            "The output must differ from both input files and the current source."
        )
    report_ids, eng_terms = (
        process_file(deleted_file) if deleted_file is not None else (set(), {})
    )
    inactive_ids = {
        str(subject)[len(base_uri) :]
        for _, subject, _, obj in _scan_rdf(rdf_file, predicates={ACTIVE})
        if obj == Literal(False)
    }
    if any("/" in identifier for identifier in inactive_ids):
        raise ValueError(
            "Backup inactive records require the unversioned NLM MeSH namespace"
        )
    seeds = inactive_ids | report_ids
    identifiers = seeds.copy()
    frontier = seeds.copy()
    while frontier:
        linked = {
            str(obj)[len(base_uri) :]
            for _, _, _, obj in _scan_rdf(rdf_file, frontier, LINKS)
            if isinstance(obj, URIRef) and str(obj).startswith(base_uri)
        }
        frontier = linked - identifiers
        identifiers.update(frontier)
    present = set()
    if current_source is not None:
        for _, subject, predicate, obj in query_rdf_stream(current_source, identifiers):
            identifier = str(subject)[len(base_uri) :]
            present.add(identifier)
            if identifier in seeds and predicate == ACTIVE and obj == Literal(True):
                raise ValueError(
                    f"Inactive status conflicts with current MeSH: {subject}"
                )
    print("Total inactive identifiers found:", len(inactive_ids))
    print("Reported deleted identifiers:", len(report_ids))
    print("Obsolete terms count:", len(eng_terms))
    lookup_terms = {URIRef(base_uri + uid): terms for uid, terms in eng_terms.items()}
    found = updated = 0
    found_ids = set()
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=output_file.parent,
            prefix=f".{output_file.name}.",
            suffix=".part",
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            for line, subject, predicate, obj in query_rdf_stream(
                rdf_file, identifiers
            ):
                identifier = str(subject)[len(base_uri) :]
                found_ids.add(identifier)
                if identifier in present or (
                    identifier in seeds and predicate == ACTIVE
                ):
                    continue
                found += 1
                if (
                    isinstance(obj, Literal)
                    and obj.language == "en"
                    and str(obj) in lookup_terms.get(subject, ())
                    and not str(obj).startswith("[OBSOLETE] ")
                ):
                    label = Literal("[OBSOLETE] " + str(obj), lang=obj.language)
                    output.write(_nt_row((subject, predicate, label)))
                    updated += 1
                else:
                    output.write(line)
                    if not line.endswith("\n"):
                        output.write("\n")

            missing = report_ids - found_ids
            if missing:
                raise ValueError(
                    "Deletion report identifiers missing from backup: "
                    + ", ".join(sorted(missing))
                )
            missing = identifiers - found_ids - present
            if missing:
                raise ValueError(
                    "Linked MeSH resources missing from backup and current source: "
                    + ", ".join(sorted(missing))
                )
            for identifier in sorted(seeds - present):
                output.write(
                    f"<{base_uri}{identifier}> <{base_uri}vocab#active> "
                    '"false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
                )
        # Windows requires the temporary file to be closed before replacement.
        temporary_path.replace(output_file)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    print(f"Found {found} triples.")
    print(f"Updated {updated} triples with [OBSOLETE] label.")
    total = found + len(seeds - present)
    summary = {
        "inactive_subjects": len(inactive_ids),
        "report_subjects": len(report_ids),
        "linked_subjects": len(identifiers - seeds),
        "current_subjects": len(present),
        "retained_subjects": len(found_ids - present),
        "triples": total,
    }
    if stats is not None:
        stats.update(summary)
    LOG.info("Inactive backup extraction: %s", summary)
    print(f"Saved {total} triples to {output_file}")
    return total
