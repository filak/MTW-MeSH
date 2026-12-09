"""Validate structural SPARQL inputs and serialize complete RDF terms."""

import json
import re

from flask import current_app
from rdflib import URIRef
from werkzeug.exceptions import BadRequest


def choice(value: str, allowed: set[str]) -> str:
    """Reject values outside a fixed set without disclosing the input."""
    if not isinstance(value, str) or value not in allowed:
        raise BadRequest("Invalid SPARQL option")
    return value


def mesh_id(value: str) -> str:
    """Accept source identifiers, including concept and term identifiers."""
    if not isinstance(value, str) or not re.fullmatch(r"[DCQMT][0-9]{6,9}", value):
        raise BadRequest("Invalid MeSH identifier")
    return value


def language(value: str) -> str:
    """Allow the source language and the configured target language."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z]+(?:-[A-Za-z0-9]+)*", value
    ):
        raise BadRequest("Invalid RDF language")
    return choice(value, {"en", current_app.config["TARGET_LANG"]})


def literal(value: str, lang: str | None = None) -> str:
    """Serialize text once, including delimiters and an optional language tag."""
    if not isinstance(value, str):
        raise BadRequest("Invalid RDF literal")
    # JSON string escapes are also valid in SPARQL short quoted literals.
    # Avoid triple-quoted output and keep tabs and newlines escaped.
    encoded = json.dumps(value, ensure_ascii=False)
    return encoded + ("@" + language(lang) if lang else "")


def resource(value: str) -> str:
    """Accept source IDs, custom UUIDs, and legacy Czech IDs in their namespaces."""
    if not isinstance(value, str):
        raise BadRequest("Invalid RDF resource")
    source = current_app.config["SOURCE_NS"]
    target = current_app.config["TARGET_NS"]
    if value.startswith(source):
        mesh_id(value[len(source) :])
    elif value.startswith(target):
        if not re.fullmatch(
            r"(?:[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|cze[0-9]{7})",
            value[len(target) :],
        ):
            raise BadRequest("Invalid custom identifier")
    else:
        raise BadRequest("Invalid RDF namespace")
    # URIRef.n3 also rejects characters that cannot occur in an IRIREF.
    try:
        return URIRef(value).n3()
    except Exception as exc:
        raise BadRequest("Invalid RDF resource") from exc


def concept(value: str) -> str:
    """Expand the application's existing single-concept prefixed names."""
    if isinstance(value, str):
        for prefix, setting in (("mesh:", "SOURCE_NS"), ("meshx:", "TARGET_NS")):
            if value.startswith(prefix):
                value = current_app.config[setting] + value[len(prefix) :]
                break
    return resource(value)


def predicate(value: str, kind: str = "note") -> str:
    """Map approved local predicate names to a fixed prefix."""
    allowed = {
        "note": set(current_app.config.get("DESC_NOTES", ()))
        | {"scopeNote", "sourceNote", "translatorsNote"},
        "concept": {"narrowerConcept", "broaderConcept", "relatedConcept"},
        "term": {"preferredTerm", "term"},
    }
    choice(value, allowed[kind])
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", value):
        raise BadRequest("Invalid RDF predicate")
    return "mesht:" + value


def object_type(value: str) -> str:
    """Allow only the object types used in broader and narrower predicates."""
    return choice(value, {"Descriptor", "Qualifier"})


def year(value: str) -> str:
    """Validate a year before it becomes part of a namespace IRI."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}", value):
        raise BadRequest("Invalid MeSH year")
    return value


FILTERS = {
    "sparql_literal": literal,
    "sparql_resource": resource,
    "sparql_mesh_id": mesh_id,
    "sparql_concept": concept,
    "sparql_predicate": predicate,
    "sparql_object_type": object_type,
    "sparql_year": year,
}
