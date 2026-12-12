import argparse
from collections.abc import Iterator
import csv
import gzip
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from rdflib import Graph, Literal, URIRef
from rdflib.term import Identifier
from tqdm import tqdm

base_uri = "http://id.nlm.nih.gov/mesh/"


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
    subjects = {f"<{base_uri}{identifier}>" for identifier in identifiers}
    if not subjects:
        return
    predicate_prefixes = (f"<{base_uri}", "<http://www.w3.org")
    with gzip.open(rdf_file, "rt", encoding="utf-8") as f:
        for line in tqdm(f, desc="Processing RDF lines", unit="line"):
            parts = line.split(None, 1)
            if not parts or parts[0] not in subjects:
                continue
            remainder = parts[1].split(None, 1) if len(parts) == 2 else []
            if not remainder or not remainder[0].startswith(predicate_prefixes):
                continue
            graph = Graph().parse(data=line, format="nt")
            if len(graph) != 1:
                raise ValueError("Expected one N-Triples statement per selected line.")
            subject, predicate, obj = next(iter(graph))
            yield line, subject, predicate, obj


def extract_deleted(
    rdf_file: str | Path, deleted_file: str | Path, output_file: str | Path
) -> int:
    """Stream the extracted subset to a temporary file and publish on success."""
    output_file = Path(output_file)
    if output_file.resolve() in {
        Path(rdf_file).resolve(),
        Path(deleted_file).resolve(),
    }:
        raise ValueError("The output must differ from both input files.")
    identifiers, eng_terms = process_file(deleted_file)
    print("Total inactive identifiers found:", len(identifiers))
    print("Obsolete terms count:", len(eng_terms))
    lookup_terms = {URIRef(base_uri + uid): terms for uid, terms in eng_terms.items()}
    found = updated = 0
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
                found += 1
                if (
                    isinstance(obj, Literal)
                    and obj.language == "en"
                    and str(obj) in lookup_terms.get(subject, ())
                    and not str(obj).startswith("[OBSOLETE] ")
                ):
                    label = Literal("[OBSOLETE] " + str(obj), lang=obj.language)
                    # RDFLib handles quotes, backslashes, and language tags.
                    graph = Graph()
                    graph.add((subject, predicate, label))
                    output.write(graph.serialize(format="nt"))
                    updated += 1
                else:
                    output.write(line)
                    if not line.endswith("\n"):
                        output.write("\n")

            for identifier in sorted(identifiers):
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
    total = found + len(identifiers)
    print(f"Saved {total} triples to {output_file}")
    return total


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract inactive items from your MeSH RDF backup dataset"
    )
    parser.add_argument(
        "meshrdf", help="Path to the gzipped MeSH RDF N-Triples dataset"
    )
    parser.add_argument("deleted", help="Path to the deleted_mh.txt TSV file")
    parser.add_argument("--out", help="Output file", default="mesh_inactive_new.nt")
    args = parser.parse_args()
    try:
        extract_deleted(args.meshrdf, args.deleted, args.out)
    except Exception as exc:
        print(f"Extraction failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
