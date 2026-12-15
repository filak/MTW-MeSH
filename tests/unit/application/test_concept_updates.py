"""Regressions for concept edits through the real SPARQL update boundary."""

from types import SimpleNamespace
import json

import pytest
from rdflib import Graph, Literal, Namespace
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate


@pytest.mark.parametrize(
    "concept,relationship",
    [
        ("http://id.nlm.nih.gov/mesh/M000001", None),
        ("http://example.test/mesh/00000000-0000-0000-0000-000000000001", None),
        (
            "http://example.test/mesh/00000000-0000-0000-0000-000000000001",
            "narrowerConcept",
        ),
    ],
)
@pytest.mark.parametrize("not_translatable", [False, True])
def test_concept_edit_with_optional_relationship(
    web_client, web_app, account, monkeypatch, concept, relationship, not_translatable
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    for key, value in {
        "TARGET_LANG": "cs",
        "SOURCE_NS_VOCAB": "http://id.nlm.nih.gov/mesh/vocab#",
        "SPARQL_HOST": "http://example.test/",
        "SPARQL_DATASET": "mesh",
        "CHAR_NORM_MAP": [],
    }.items():
        monkeypatch.setitem(web_app.config, key, value)
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(routes.sparql, "parseDescriptor", lambda data: {})
    monkeypatch.setattr(routes.mtu, "getParamsForAudit", lambda *args: {"terms": []})
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "Updated")
    sent = []

    def post(url, **kwargs):
        sent.append(kwargs["data"].decode("utf-8"))
        return SimpleNamespace(status_code=204, close=lambda: None)

    monkeypatch.setattr(routes.sparql.requests, "post", post)
    data = {
        "action": "update",
        "concept": concept,
        "label": "Test concept",
        "form_changed": "true",
        "prefTermNew": "row1",
        "term1___rowid": "row1",
        "term1___prefLabel": "Updated term",
        "term1___lexicalTag": "NON",
    }
    if relationship:
        data["concept-rel"] = relationship
    if not_translatable:
        data["concept-notrx"] = "on"

    response = web_client.post("/update_concept/dui:D000001/pref:M000001", data=data)

    assert response.status_code == 302
    assert len(sent) == 1
    parseUpdate(sent[0])
    assert f"<{concept}> mesht:notTranslatable ?o" in sent[0]
    if not_translatable:
        assert 'mesht:notTranslatable "true"' in sent[0]
        assert "### DELETE ALL CONCEPT TERMS ###" in sent[0]
        assert "Updated term" not in sent[0]
    else:
        assert '"Updated term"@cs' in sent[0]
        assert ("### UPSERT CONCEPT ###" in sent[0]) == bool(relationship)


@pytest.mark.parametrize("target_lang", ["cs", "fr"])
@pytest.mark.parametrize("restore_fails", [False, True])
def test_reject_notrx_restores_terms_before_resolving_audit(
    web_client, web_app, account, monkeypatch, target_lang, restore_fails
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    source = Namespace("http://id.nlm.nih.gov/mesh/")
    target = Namespace(web_app.config["TARGET_NS"])
    vocab = Namespace("http://example.test/vocab/")
    for key, value in {
        "TARGET_LANG": target_lang,
        "SOURCE_NS_VOCAB": str(source) + "vocab#",
        "TRX_NS_VOCAB": str(vocab),
        "SPARQL_HOST": "http://example.test/",
        "SPARQL_DATASET": "mesh",
    }.items():
        monkeypatch.setitem(web_app.config, key, value)

    concept = source.M000001
    preferred = target["00000000-0000-0000-0000-000000000001"]
    synonym = target["00000000-0000-0000-0000-000000000002"]
    terms = [
        {
            "rt": str(preferred),
            "ttype": "B",
            "prefLabel": "Preferred label",
            "lang": target_lang,
            "lexicalTag": "NON",
            "tpid": "P000001",
            "dateCreated": "2020-01-02",
            "dateUpdated": "2025-03-04",
            "active": "true",
            "altLabel": "Alternative label",
            "tnote": "Term note",
        },
        {
            "rt": str(synonym),
            "ttype": "N",
            "prefLabel": "Synonym",
            "lang": target_lang,
            "lexicalTag": "",
            "active": "false",
        },
    ]
    graph = Graph()
    graph.add((source.D000001, vocab.concept, concept))
    graph.add((source.M000002, vocab.relatedConcept, concept))
    xsd = Namespace("http://www.w3.org/2001/XMLSchema#")
    for term, uri, relation in (
        (terms[0], preferred, vocab.preferredTerm),
        (terms[1], synonym, vocab["term"]),
    ):
        graph.add((concept, relation, uri))
        graph.add((uri, vocab.prefLabel, Literal(term["prefLabel"], lang=target_lang)))
        graph.add((uri, vocab.active, Literal(term["active"], datatype=xsd.boolean)))
        for field, predicate in (
            ("lexicalTag", vocab.lexicalTag),
            ("tpid", vocab.identifier),
            ("altLabel", vocab.altLabel),
            ("tnote", vocab.translatorsNote),
        ):
            if term.get(field):
                graph.add((uri, predicate, Literal(term[field])))
        for field in ("dateCreated", "dateUpdated"):
            if field in term:
                graph.add((uri, vocab[field], Literal(term[field], datatype=xsd.date)))
    original = set(graph)
    sent = []
    failure = {"enabled": False}
    apid = None

    def post(url, **kwargs):
        update = kwargs["data"].decode("utf-8")
        if "sparql-query" in kwargs["headers"]["Content-Type"]:
            parseQuery(update)
            return SimpleNamespace(
                status_code=200,
                close=lambda: None,
                raise_for_status=lambda: None,
                json=lambda: json.loads(graph.query(update).serialize(format="json")),
            )
        parseUpdate(update)
        sent.append(update)
        if apid:
            assert not routes.mdb.getAuditRecord(apid).get("resolvedby")
        if failure["enabled"]:
            return SimpleNamespace(status_code=503, close=lambda: None)
        graph.update(update)
        return SimpleNamespace(status_code=204, close=lambda: None)

    monkeypatch.setattr(routes.sparql.requests, "post", post)
    with web_app.app_context():
        assert routes.sparql.updateSparqlBatch(
            "concept",
            concept_list=[{"operation": "set_notrx", "concept": str(concept)}],
        )
        apid = routes.mdb.addAudit(
            "reviewer",
            userid=1,
            opid="M000001",
            dui="D000001",
            event="set_notrx",
            tstate="pending",
            params=json.dumps(
                {
                    "curi": str(concept),
                    "old": {"terms": terms, "ntx": False},
                }
            ),
        )["apid"]
    assert (concept, vocab.notTranslatable, Literal(True)) in graph
    assert not list(graph.triples((preferred, None, None)))
    assert not list(graph.triples((synonym, None, None)))
    data = {
        "dui": "D000001",
        "cui": "M000001",
        "apid": apid,
        "approved": "false",
        "event": "set_notrx",
    }

    if restore_fails:
        failure["enabled"] = True
        assert web_client.post("/update_audit/", data=data).status_code == 302
        with web_app.app_context():
            audit = routes.mdb.getAuditRecord(apid)
            assert audit["tstate"] == "pending"
            assert not audit.get("resolvedby")
        assert (concept, vocab.notTranslatable, Literal(True)) in graph
        failure["enabled"] = False

    assert web_client.post("/update_audit/", data=data).status_code == 302
    assert set(graph) == original
    with web_app.app_context():
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == "rejected"
        assert audit["resolvedby"] == "reviewer"
    assert len(sent) == (3 if restore_fails else 2)


def test_reject_notrx_without_term_snapshot_remains_pending(
    web_client, web_app, account, monkeypatch
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    with web_app.app_context():
        apid = routes.mdb.addAudit(
            "reviewer",
            event="set_notrx",
            dui="D000001",
            tstate="pending",
            params=json.dumps(
                {"curi": "http://id.nlm.nih.gov/mesh/M000001", "old": {}}
            ),
        )["apid"]

    def unexpected_update(*args, **kwargs):
        pytest.fail("A missing term snapshot must not cause an RDF update")

    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", unexpected_update)
    response = web_client.post(
        "/update_audit/",
        data={
            "dui": "D000001",
            "apid": apid,
            "approved": "false",
            "event": "set_notrx",
        },
    )
    assert response.status_code == 302
    with web_app.app_context():
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == "pending"
        assert not audit.get("resolvedby")
