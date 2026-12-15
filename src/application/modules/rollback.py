"""Verify live RDF before reversing a pending proposal."""

import json
from contextlib import ExitStack, nullcontext

from flask import current_app as app
from werkzeug.exceptions import BadRequest

from application.modules import sparql, utils
from shared import sparql as shared_sparql
from shared.sparql_terms import resource

NOTE_EVENTS = {
    "insert_sourceNote",
    "update_sourceNote",
    "delete_sourceNote",
    "delete_scopeNote",
    "delete_scopeNoteTrx",
}
AUTOMATIC_EVENTS = NOTE_EVENTS | {"insert_concept", "delete_concept", "set_notrx"}

MISSING = "The audit snapshot is incomplete or unverified. A manual review is required."
UNAVAILABLE = "Cannot read the current RDF data. Try again later."
CHANGED = "The current RDF data differs from the proposal. Review the current data and audit history."
ALREADY = "The previous value is already present. Review the audit history."
FAILED = "Cannot confirm the RDF update. Check the current data before retrying."


class RollbackCancelled(Exception):
    """The reviewer must resolve a conflict or retry the pending proposal."""


def _restore_note(event, params, uri, dui, cache):
    old, new = params.get("old"), params.get("new")
    predicate = "sourceNote" if event.endswith("_sourceNote") else "scopeNote"
    lang = "en" if event == "delete_scopeNote" else app.config["TARGET_LANG"]
    if (
        params.get("rdf_verified") is not True
        or params.get("predicate") != predicate
        or params.get("lang") != lang
        or not isinstance(old, str)
        or not isinstance(new, str)
        or (not new) != event.startswith("delete_")
        or (not old) != event.startswith("insert_")
    ):
        raise RollbackCancelled(MISSING)
    current = sparql.note_value(uri, predicate, lang)
    if current is None:
        raise RollbackCancelled(UNAVAILABLE)
    if current == old:
        raise RollbackCancelled(ALREADY)
    if current != new:
        raise RollbackCancelled(CHANGED)
    if not sparql.updateTriple(
        template="note",
        insert=bool(old),
        uri=uri,
        predicate=predicate,
        value=old,
        expected=new,
        lang=lang,
        dui=dui,
        cache=cache,
    ):
        raise RollbackCancelled(FAILED)
    return "Concept note changes REVERTED"


def _restore_terms(params, uri, dui, cache):
    old = params.get("old")
    if (
        not isinstance(old, dict)
        or not isinstance(old.get("terms"), list)
        or old.get("ntx") is not False
    ):
        raise RollbackCancelled(MISSING)
    terms = []
    for term in old["terms"]:
        if (
            not isinstance(term, dict)
            or term.get("ttype") not in ("B", "N")
            or not isinstance(term.get("prefLabel"), str)
            or not term["prefLabel"]
            or term.get("lang") != app.config["TARGET_LANG"]
        ):
            raise RollbackCancelled(MISSING)
        resource(term.get("rt"))
        terms.append(
            dict(
                term,
                operation="restore",
                concept=uri,
                turi=term["rt"],
                rel="preferredTerm" if term["ttype"] == "B" else "term",
            )
        )
    result = shared_sparql.getSparqlData(
        "notrx_rollback", concept=uri, query=[term["rt"] for term in terms]
    )
    if not isinstance(result, dict) or not isinstance(result.get("boolean"), bool):
        raise RollbackCancelled(UNAVAILABLE)
    if not result["boolean"]:
        raise RollbackCancelled(CHANGED)
    if not sparql.updateSparqlBatch(
        "concept",
        concept_list=[dict(operation="clear_notrx", concept=uri, notrx="ok")],
        term_list=terms,
        dui=dui,
        cache=cache,
    ):
        raise RollbackCancelled(FAILED)
    return "Concept terms RESTORED and concept SET as Translatable"


def _ordered(snapshot):
    return dict(
        snapshot,
        terms=sorted(
            snapshot["terms"], key=lambda term: json.dumps(term, sort_keys=True)
        ),
    )


def _restore_concept(event, params, uri, dui, cache):
    new = params.get("new")
    old = params.get("old")
    restore = event == "delete_concept"
    if (
        not uri.startswith(app.config["TARGET_NS"])
        or not isinstance(old, dict)
        or not isinstance(new, dict)
        or not isinstance(new.get("terms"), list)
        or not new["terms"]
        or not {"cui", "active", "rel", "sourceNote", "ntx"} <= new.keys()
        or new["cui"] != utils.getCui(uri)
        or (restore and not isinstance(old.get("terms"), list))
        or (restore and (not new.get("dateDeleted") or new["active"] != "false"))
        or (not restore and new["active"] != "true")
    ):
        raise RollbackCancelled(MISSING)
    current = utils.getParamsForAudit(dui, uri, utils.getCui(uri))
    if not current:
        raise RollbackCancelled(UNAVAILABLE)
    if "terms" not in current:
        raise RollbackCancelled(CHANGED)
    if restore and _ordered(current) == _ordered(old):
        raise RollbackCancelled(ALREADY)
    if _ordered(current) != _ordered(new):
        raise RollbackCancelled(CHANGED)
    if not sparql.updateSparqlBatch(
        "concept",
        concept_list=[dict(concept=uri, operation="restore" if restore else "delete")],
        term_list=[],
        dui=dui,
        cache=cache,
    ):
        raise RollbackCancelled(FAILED)
    return "Concept RESTORED" if restore else "Concept proposal REJECTED"


def reverse_proposal(audit: dict, cache, edits: ExitStack | None = None) -> str:
    """Return a success message only after the guarded rollback succeeds."""
    try:
        params = json.loads(audit.get("params") or "{}")
        if not isinstance(params, dict):
            raise RollbackCancelled(MISSING)
        uri = params.get("curi")
        resource(uri)
        event = audit["event"]
        dui = audit["dui"]
        with nullcontext(edits) if edits is not None else ExitStack() as stack:
            stack.enter_context(utils.concept_edit_lock(uri))
            if event in NOTE_EVENTS:
                return _restore_note(event, params, uri, dui, cache)
            if event == "set_notrx":
                return _restore_terms(params, uri, dui, cache)
            return _restore_concept(event, params, uri, dui, cache)
    except (BadRequest, json.JSONDecodeError, KeyError, TypeError) as error:
        raise RollbackCancelled(MISSING) from error
