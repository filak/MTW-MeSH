"""Serialize translation writes and synchronize the derived lookup with RDF."""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from flask import abort, current_app as app, flash, g, has_request_context
import requests

from mtw.locking import LockBusy
from shared.term_lookup import (
    FIELDS,
    LookupUnavailable,
    TermLookup,
    comparison_key,
    render_query,
)
from shared.utils import get_instance_dir, getSparqlEndpoint


def current_lookup() -> TermLookup:
    """Use the selected instance rather than the process working directory."""
    return TermLookup(Path(get_instance_dir(app, "")), app.config)


def duplicate_listing() -> list[dict]:
    """Group SQL duplicate rows for the ToDo page without reading RDF."""
    try:
        rows = current_lookup().duplicate_rows()
    except LockBusy:
        abort(409, "Another translation edit is running. Try again.")
    except LookupUnavailable as error:
        abort(503, str(error))
    except (OSError, sqlite3.Error, ValueError) as error:
        app.logger.error(
            "Translation duplicate listing failed (%s)", type(error).__name__
        )
        abort(503, "Cannot read translation duplicates. Check the translation lookup.")
    groups = {}
    matches = {}
    for row in rows:
        key = (row["record_group"], row["language"], row["comparison_key"])
        if key not in groups:
            groups[key] = dict(
                group=row["record_group"],
                label=row["comparison_key"],
                count=row["term_count"],
                matches=[],
            )
        match_key = (*key, row["descriptor_uri"], row["term_uri"], row["label"])
        if match_key not in matches:
            matches[match_key] = dict(
                descriptor=row["descriptor_uri"].rsplit("/", 1)[-1],
                label=row["label"],
                preferred=False,
            )
            groups[key]["matches"].append(matches[match_key])
        matches[match_key]["preferred"] |= row["preferred"] == "true"
    for group in groups.values():
        group["matches"].sort(key=lambda match: (match["descriptor"], match["label"]))
    return list(groups.values())


@contextmanager
def edit_session() -> Iterator[TermLookup]:
    """Hold one lookup mutex across checking, RDF writes, and synchronization."""
    existing = getattr(g, "translation_lookup", None)
    if existing is not None:
        yield existing
        return
    lookup = current_lookup()
    try:
        with lookup.locked():
            try:
                lookup.require_ready()
            except LookupUnavailable as error:
                abort(503, str(error))
            g.translation_lookup = lookup
            try:
                yield lookup
            finally:
                g.pop("translation_lookup", None)
    except LockBusy:
        abort(409, "Another translation edit is running. Try again.")


def filter_conflicts(terms: list[dict], dui: str) -> tuple[list[dict], list[str]]:
    """Skip conflicting edits, including collisions with retained skipped values."""
    lookup = g.translation_lookup
    remaining = list(terms)
    skipped = []
    concepts = {term["concept"] for term in terms}
    concepts.update(lookup.owners(term["turi"] for term in terms))
    groups = lookup.groups(concepts)
    groups.add("qualifiers" if dui.startswith("Q") else "descriptors")
    while remaining:
        labels = [
            term["prefLabel"] for term in remaining if term["operation"] != "delete"
        ]
        exclude = {term["turi"] for term in remaining}
        matches = {}
        for group in groups:
            for label, rows in lookup.conflicts(group, labels, exclude).items():
                matches.setdefault(label, []).extend(rows)
        if not matches:
            break
        accepted = []
        for term in remaining:
            label = term["prefLabel"]
            if term["operation"] != "delete" and label in matches:
                identifiers = sorted(
                    {row["descriptor"].rsplit("/", 1)[-1] for row in matches[label]}
                )
                skipped.append(label + " (" + ", ".join(identifiers) + ")")
            else:
                accepted.append(term)
        remaining = accepted
    return remaining, skipped


def _read_rows(concepts, inactive=False):
    query = render_query(app.config, sorted(concepts), inactive=inactive)
    with closing(
        requests.post(
            getSparqlEndpoint(),
            headers={
                "Content-Type": "application/sparql-query; charset=utf-8",
                "Accept": "application/sparql-results+json",
            },
            data=query.encode("utf-8"),
            timeout=60,
        )
    ) as response:
        response.raise_for_status()
        result = response.json()
    bindings = result["results"]["bindings"]
    if not isinstance(bindings, list):
        raise ValueError("Invalid translation lookup query response")
    return [{field: row[field]["value"] for field in FIELDS} for row in bindings]


def run_update(
    write: Callable[[], bool],
    concept_list: list[dict],
    term_list: list[dict],
    dui: str | None,
) -> bool:
    """Keep recovery information durable until the actual RDF state is indexed."""
    if not concept_list and not term_list:
        return write()
    rdf_changed = False
    try:
        with edit_session() as lookup:
            concepts = {term["concept"] for term in term_list}
            concepts.update(item["concept"] for item in concept_list)
            touched_uris = {term["turi"] for term in term_list}
            touched_uris.update(lookup.term_uris(concepts))
            concepts.update(lookup.owners(touched_uris))
            groups = lookup.groups(concepts)
            if dui:
                groups.add("qualifiers" if dui.startswith("Q") else "descriptors")
            candidates = [
                term
                for term in term_list
                if term["operation"] != "delete"
                and not (
                    term["operation"] == "restore" and term.get("active") == "false"
                )
            ]
            restoring = any(item["operation"] == "restore" for item in concept_list)
            if restoring or (
                not term_list
                and any(
                    item["operation"] in {"insert", "upsert"} for item in concept_list
                )
            ):
                restored = _read_rows(concepts, inactive=restoring)
                concepts.update(row["concept"] for row in restored)
                groups.update(row["group"] for row in restored)
                candidates.extend(
                    dict(turi=row["term"], prefLabel=row["label"]) for row in restored
                )
            if candidates and not groups:
                raise LookupUnavailable(
                    "Cannot determine the translation uniqueness group."
                )
            exclude = {term["turi"] for term in term_list} | {
                term["turi"] for term in candidates
            }
            # Rollback must not reintroduce labels claimed by another concept.
            labels = [term["prefLabel"] for term in candidates]
            repeated = {}
            for term in candidates:
                repeated.setdefault(
                    comparison_key(
                        term["prefLabel"], app.config.get("CHAR_NORM_MAP", ())
                    ),
                    set(),
                ).add(term["turi"])
            if any(len(uris) > 1 for uris in repeated.values()) or any(
                lookup.conflicts(group, labels, exclude) for group in groups
            ):
                if has_request_context():
                    flash(
                        "Duplicate translation terms prevent this update. Review the current translations.",
                        "warning",
                    )
                return False
            lookup.mark_dirty(concepts)
            if not write():
                if has_request_context():
                    flash(
                        "Cannot confirm the RDF update. Stop services and run mtw rdf rebuild-lookup before editing terms.",
                        "warning",
                    )
                return False
            rdf_changed = True
            rows = _read_rows(concepts)
            concepts.update(row["concept"] for row in rows)
            lookup.replace_concepts(concepts, rows)
            return True
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        LookupUnavailable,
        requests.RequestException,
    ) as error:
        app.logger.error(
            "Translation lookup synchronization failed (%s)", type(error).__name__
        )
        if has_request_context():
            message = (
                "RDF changed, but translation lookup synchronization failed."
                if rdf_changed
                else "Cannot verify the translation lookup."
            )
            flash(
                message
                + " Stop services and run mtw rdf rebuild-lookup before editing terms.",
                "warning",
            )
        return False
