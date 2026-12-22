"""Streaming namespace replacement shared with the standalone MeSH tool."""

import gzip
from pathlib import Path
import re

from rdflib import Literal, URIRef

from mtw.files import staged
from mtw.rdf_io import write_triples

MESH_NAMESPACE = "http://id.nlm.nih.gov/mesh/"
VERSIONED_MESH = re.compile(r"<http://id\.nlm\.nih\.gov/mesh/[0-9]{4}/")


def _open_source(source: Path):
    opener = gzip.open if source.suffix.lower() == ".gz" else open
    return opener(source, "rt", encoding="utf-8")


def replace_namespaces(
    source: Path, target: Path, pattern: re.Pattern[str], replacement: str
) -> int:
    """Replace URI prefixes in RDF terms without changing literal text."""

    def iri(value):
        text = pattern.sub(lambda match: replacement, "<" + str(value) + ">")
        return URIRef(text[1:-1])

    def transform(triple):
        return tuple(
            (
                iri(term)
                if isinstance(term, URIRef)
                else (
                    Literal(str(term), datatype=iri(term.datatype), normalize=False)
                    if isinstance(term, Literal) and term.datatype
                    else term
                )
            )
            for term in triple
        )

    with (
        staged(target) as pending,
        gzip.open(pending, "wt", encoding="utf-8") as output,
    ):
        result = write_triples(source, output, transform)
    return result["triplesCount"]


def normalize_mesh(source: Path, target: Path) -> Path:
    """Return a normalized gzip copy only if a versioned MeSH prefix occurs."""
    with _open_source(source) as stream:
        if not any(VERSIONED_MESH.search(line) for line in stream):
            return source
    replace_namespaces(source, target, VERSIONED_MESH, "<" + MESH_NAMESPACE)
    return target
