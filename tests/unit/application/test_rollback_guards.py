"""Check proposal conflicts against local RDF and the real audit database."""

import json
from types import SimpleNamespace

import pytest
from rdflib import Graph, Literal, Namespace
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate

from application.modules import database as mdb

CONCEPT = Namespace("http://id.nlm.nih.gov/mesh/").M000001
VOCAB = Namespace("http://example.test/vocab/")
CUSTOM = Namespace("http://example.test/mesh/")["00000000-0000-0000-0000-000000000001"]


@pytest.fixture
def rdf(web_client, web_app, account, monkeypatch):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    for key, value in {
        "TARGET_LANG": "fr",
        "SOURCE_NS_VOCAB": "http://id.nlm.nih.gov/mesh/vocab#",
        "TRX_NS_VOCAB": str(VOCAB),
        "SPARQL_HOST": "http://example.test/",
        "SPARQL_DATASET": "mesh",
        "CHAR_NORM_MAP": [],
    }.items():
        monkeypatch.setitem(web_app.config, key, value)
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)
    state = SimpleNamespace(
        graph=Graph(), writes=[], unavailable=False, before_write=None
    )

    def post(url, **kwargs):
        body = kwargs["data"].decode()
        if "sparql-update" in kwargs["headers"]["Content-Type"]:
            parseUpdate(body)
            if state.before_write:
                state.before_write()
            state.writes.append(body)
            state.graph.update(body)
            return SimpleNamespace(status_code=204, close=lambda: None)
        parseQuery(body)
        result = (
            None
            if state.unavailable
            else json.loads(state.graph.query(body).serialize(format="json"))
        )
        return SimpleNamespace(
            status_code=200,
            json=lambda: result,
            raise_for_status=lambda: None,
            close=lambda: None,
        )

    monkeypatch.setattr(routes.sparql.requests, "post", post)
    return state


def edit(client, original, **extra):
    fields = {
        "concept": str(CONCEPT),
        "label": "Test",
        "propose": "true",
        "source_note_changed": "true",
        "source_note_original": original,
        "source_note": "Proposed",
        "scnt_changed": "false",
        "scne_changed": "false",
        **extra,
    }
    assert client.post("/update_scopenote/dui:D000001", data=fields).status_code == 302


def reject(client, apid):
    fields = {
        "dui": "D000001",
        "approved": "false",
        "apid": apid,
        "event": "ignored",
        "anote": "Review",
    }
    assert client.post("/update_audit/", data=fields).status_code == 302


def test_rollback_cannot_overlap_another_edit_on_the_same_concept(
    web_client, web_app, rdf
):
    from application.modules.utils import concept_edit_lock

    edit(web_client, "")
    with web_app.app_context():
        [audit] = mdb.getAuditForItem("D000001")
        with concept_edit_lock(str(CONCEPT)):
            response = web_client.post(
                "/update_audit/",
                data={"dui": "D000001", "approved": "false", "apid": audit["apid"]},
            )
            assert response.status_code == 409
            assert mdb.getAuditRecord(audit["apid"]) == audit
    assert len(rdf.writes) == 1
    reject(web_client, audit["apid"])
    assert len(rdf.writes) == 2


def test_stale_second_note_cancels_whole_form(web_client, web_app, rdf):
    rdf.graph.add((CONCEPT, VOCAB.scopeNote, Literal("Current", lang="fr")))
    edit(web_client, "", scnt_changed="true", scnt_original="Stale", scnt="Updated")
    assert not rdf.writes
    with web_app.app_context():
        assert not mdb.getAuditForItem("D000001")
    with web_client.session_transaction() as session:
        assert "changed" in session["_flashes"][-1][1]


@pytest.mark.parametrize("original", ["Forged", ""])
def test_original_must_match_rdf(web_client, web_app, rdf, original):
    rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal("Current", lang="fr")))
    edit(web_client, original)
    assert not rdf.writes
    with web_app.app_context():
        assert not mdb.getAuditForItem("D000001")


@pytest.mark.parametrize(
    "current,warning",
    [
        ("Proposed", None),
        ("Edited later", "differs"),
        ("Original  text", "already"),
        (None, "read"),
        ("Concurrent", "confirm"),
    ],
)
def test_source_note_rollback_checks_live_rdf(
    web_client, web_app, rdf, current, warning
):
    rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal("Original  text", lang="fr")))
    rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal("English", lang="en")))
    edit(web_client, "Original  text")
    with web_app.app_context():
        [audit] = mdb.getAuditForItem("D000001")
        assert json.loads(audit["params"])["old"] == "Original  text"

    def replace():
        rdf.graph.set((CONCEPT, VOCAB.sourceNote, Literal(current, lang="fr")))

    if current is None:
        rdf.unavailable = True
    elif current == "Concurrent":
        rdf.before_write = replace
    elif warning:
        replace()
    reject(web_client, audit["apid"])
    with web_app.app_context():
        after = mdb.getAuditRecord(audit["apid"])
    if warning:
        assert after == audit
        with web_client.session_transaction() as session:
            assert warning in session["_flashes"][-1][1].lower()
        assert len(rdf.writes) == (2 if current == "Concurrent" else 1)
        assert (
            CONCEPT,
            VOCAB.sourceNote,
            Literal(current or "Proposed", lang="fr"),
        ) in rdf.graph
    else:
        assert after["tstate"] == "rejected"
        assert (
            CONCEPT,
            VOCAB.sourceNote,
            Literal("Original  text", lang="fr"),
        ) in rdf.graph
        assert (CONCEPT, VOCAB.sourceNote, Literal("English", lang="en")) in rdf.graph


@pytest.mark.parametrize("field,lang", [("scne", "en"), ("scnt", "fr")])
def test_recreated_scope_note_blocks_rollback(web_client, web_app, rdf, field, lang):
    rdf.graph.add((CONCEPT, VOCAB.scopeNote, Literal("Old", lang=lang)))
    edit(
        web_client,
        "",
        source_note_changed="false",
        **{field + "_changed": "true", field + "_original": "Old", field: ""},
    )
    with web_app.app_context():
        [audit] = mdb.getAuditForItem("D000001")
    rdf.graph.add((CONCEPT, VOCAB.scopeNote, Literal("Later", lang=lang)))
    reject(web_client, audit["apid"])
    assert len(rdf.writes) == 1
    with web_app.app_context():
        assert mdb.getAuditRecord(audit["apid"]) == audit


def test_unverified_history_requires_manual_review(web_client, web_app, rdf):
    rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal("New", lang="fr")))
    with web_app.app_context():
        apid = mdb.addAudit(
            "author",
            event="update_sourceNote",
            dui="D000001",
            tstate="pending",
            params=json.dumps(
                {
                    "curi": str(CONCEPT),
                    "predicate": "sourceNote",
                    "lang": "fr",
                    "old": "Unverified",
                    "new": "New",
                }
            ),
        )["apid"]
    reject(web_client, apid)
    assert not rdf.writes
    with web_app.app_context():
        assert mdb.getAuditRecord(apid)["tstate"] == "pending"
    with web_client.session_transaction() as session:
        assert "manual" in session["_flashes"][-1][1].lower()


@pytest.mark.parametrize("old,new", [("", "Created"), ("Removed", "")])
def test_source_note_insert_and_delete_round_trip(web_client, web_app, rdf, old, new):
    if old:
        rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal(old, lang="fr")))
    original = set(rdf.graph)
    edit(web_client, old, source_note=new)
    with web_app.app_context():
        [audit] = mdb.getAuditForItem("D000001")
    reject(web_client, audit["apid"])
    assert set(rdf.graph) == original
    with web_app.app_context():
        assert mdb.getAuditRecord(audit["apid"])["tstate"] == "rejected"


@pytest.mark.parametrize("failure", ["missing", "ambiguous", "race"])
def test_failed_note_checks_cannot_overwrite_a_newer_value(
    web_client, web_app, rdf, failure
):
    later = (CONCEPT, VOCAB.sourceNote, Literal("Later", lang="fr"))
    if failure == "race":
        rdf.before_write = lambda: rdf.graph.add(later)
    elif failure == "ambiguous":
        rdf.graph.add(later)
        rdf.graph.add((CONCEPT, VOCAB.sourceNote, Literal("Second", lang="fr")))
    else:
        rdf.unavailable = True
    edit(web_client, "")
    if failure != "missing":
        assert later in rdf.graph
    assert (CONCEPT, VOCAB.sourceNote, Literal("Proposed", lang="fr")) not in rdf.graph
    with web_app.app_context():
        assert not mdb.getAuditForItem("D000001")
    with web_client.session_transaction() as session:
        assert session["_flashes"][-1][0] == "warning"


@pytest.mark.parametrize("event", ["insert_concept", "delete_concept"])
@pytest.mark.parametrize("change", ["note", "term", "relation", None])
def test_concept_rejection_requires_matching_snapshot(
    web_client, web_app, rdf, event, change
):
    from application.modules import utils

    source = Namespace(web_app.config["SOURCE_NS"])
    target = Namespace(web_app.config["TARGET_NS"])
    term = target["00000000-0000-0000-0000-000000000002"]
    synonym = target["00000000-0000-0000-0000-000000000003"]
    graph = rdf.graph
    graph.add((source.D000001, VOCAB.concept, CUSTOM))
    graph.add((CONCEPT, VOCAB.relatedConcept, CUSTOM))
    graph.add((CUSTOM, VOCAB.preferredTerm, term))
    graph.add((term, VOCAB.prefLabel, Literal("Preferred", lang="fr")))
    graph.add((CUSTOM, VOCAB["term"], synonym))
    graph.add((synonym, VOCAB.prefLabel, Literal("Other", lang="fr")))
    with web_app.app_context():
        cui = utils.getCui(str(CUSTOM))
        old = {}
        if event == "delete_concept":
            old = utils.getParamsForAudit("D000001", str(CUSTOM), cui)
            graph.add((CUSTOM, VOCAB.active, Literal(False)))
            graph.add((CUSTOM, VOCAB.dateDeleted, Literal("2026-03-01")))
            graph.add((term, VOCAB.active, Literal(False)))
            graph.add((synonym, VOCAB.active, Literal(False)))
        new = utils.getParamsForAudit("D000001", str(CUSTOM), cui)
        new["terms"].reverse()
        apid = mdb.addAudit(
            "author",
            event=event,
            dui="D000001",
            opid=cui,
            tstate="pending",
            params=json.dumps({"curi": str(CUSTOM), "old": old, "new": new}),
        )["apid"]
    if change == "note":
        graph.add((CUSTOM, VOCAB.sourceNote, Literal("Later", lang="fr")))
    if change == "term":
        graph.set((term, VOCAB.prefLabel, Literal("Later", lang="fr")))
    if change == "relation":
        graph.remove((CONCEPT, VOCAB.relatedConcept, CUSTOM))
        graph.add((CONCEPT, VOCAB.broaderConcept, CUSTOM))
    reject(web_client, apid)
    assert len(rdf.writes) == (0 if change else 1)
    with web_app.app_context():
        assert mdb.getAuditRecord(apid)["tstate"] == (
            "pending" if change else "rejected"
        )


@pytest.mark.parametrize("change", ["flag", "terms", "reused"])
def test_changed_notrx_is_not_restored(web_client, web_app, rdf, change):
    term = {"rt": str(CUSTOM), "ttype": "B", "prefLabel": "Old", "lang": "fr"}
    params = {"curi": str(CONCEPT), "old": {"ntx": False, "terms": [term]}}
    with web_app.app_context():
        apid = mdb.addAudit(
            "author",
            event="set_notrx",
            dui="D000001",
            tstate="pending",
            params=json.dumps(params),
        )["apid"]
    if change != "flag":
        rdf.graph.add((CONCEPT, VOCAB.notTranslatable, Literal(True)))
    if change == "terms":
        rdf.graph.add((CONCEPT, VOCAB.preferredTerm, CUSTOM))
    if change == "reused":
        rdf.graph.add((CUSTOM, VOCAB.prefLabel, Literal("Reused", lang="fr")))
    reject(web_client, apid)
    assert not rdf.writes
    with web_app.app_context():
        assert mdb.getAuditRecord(apid)["tstate"] == "pending"
