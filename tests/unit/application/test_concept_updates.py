"""Regressions for concept edits through the real SPARQL update boundary."""

from types import SimpleNamespace
import json

import pytest
from rdflib import Graph, Literal, Namespace
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate


@pytest.mark.parametrize("action", ["insert", "update"])
@pytest.mark.parametrize("dui", ["D000001", "Q000001"])
@pytest.mark.parametrize(
    "labels,duplicates,remaining",
    [
        (["Biolink", "biolink"], ["Biolink", "biolink"], []),
        (["Biolink", "Biolink"], ["Biolink"], []),
        (
            ["Protein", "Biolink", " biolink "],
            ["Biolink", "biolink"],
            ["Protein"],
        ),
        (["Žluč", "žluč"], ["Žluč", "žluč"], []),
        (["Žluč", "z\u030cluc\u030c"], ["Žluč", "z\u030cluc\u030c"], []),
        (["Žluč", "zluc"], [], ["Žluč", "zluc"]),
        (["Biolink", "", ""], [], ["Biolink"]),
        (["Bio link", "Bio   link"], ["Bio link"], []),
        (["Bio–link", "bio-link"], ["Bio-link", "bio-link"], []),
        (
            ["Protein", "Biolink", "biolink", "Enzyme", "enzyme"],
            ["Biolink", "biolink", "Enzyme", "enzyme"],
            ["Protein"],
        ),
        (["Biolink", "biolink", "Protein"], ["Biolink", "biolink"], ["Protein"]),
    ],
)
def test_submitted_duplicates_are_skipped_before_writing(
    web_client,
    web_app,
    account,
    monkeypatch,
    action,
    dui,
    labels,
    duplicates,
    remaining,
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [("–", "-")])
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(routes.sparql, "parseDescriptor", lambda data: {})
    existing_uri = web_app.config["TARGET_NS"] + "00000000-0000-0000-0000-000000000002"
    monkeypatch.setattr(
        routes.mtu,
        "getParamsForAudit",
        lambda *args: {
            "terms": [
                {"rt": existing_uri, "ttype": "B", "prefLabel": "Original preferred"}
            ]
        },
    )
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "Updated")
    writes = []
    audits = []
    monkeypatch.setattr(
        routes.sparql,
        "updateSparqlBatch",
        lambda *args, **kwargs: writes.append(kwargs) or True,
    )
    monkeypatch.setattr(
        routes, "_record_rdf_change", lambda **kwargs: audits.append(kwargs) or True
    )
    data = {
        "action": action,
        "concept": (
            web_app.config["TARGET_NS"] + "00000000-0000-0000-0000-000000000001"
            if action == "insert"
            else "http://id.nlm.nih.gov/mesh/M000001"
        ),
        "label": "Test concept",
        "form_changed": "true",
        "prefTermNew": "row0",
    }
    for index, label in enumerate(labels):
        data[f"term{index}___rowid"] = f"row{index}"
        data[f"term{index}___prefLabel"] = label
        data[f"term{index}___lexicalTag"] = "NON"
    if action == "update":
        data["term0___turi"] = existing_uri

    response = web_client.post(f"/update_concept/dui:{dui}/pref:M000001", data=data)

    saves = bool(remaining) and (
        not duplicates or labels[0] in remaining or action == "update"
    )
    assert response.status_code == 302
    assert len(writes) == int(saves)
    assert len(audits) == int(saves)
    if saves:
        assert [term["prefLabel"] for term in writes[0]["term_list"]] == remaining
    if duplicates:
        with web_client.session_transaction() as session:
            warnings = [
                message
                for category, message in session.get("_flashes", [])
                if category == "warning" and "Duplicate terms" in message
            ]
            assert warnings
            assert warnings[0].startswith(
                "Duplicate terms skipped: " + "; ".join(duplicates) + "."
            )
            if remaining and not saves:
                assert "preferred term" in warnings[0]


@pytest.mark.parametrize("duplicate_existing", ["preferred", "synonym"])
@pytest.mark.parametrize("selected_preferred", ["preferred", "protein"])
def test_partial_save_preserves_skipped_rdf_and_preferred_term(
    web_client, web_app, account, monkeypatch, duplicate_existing, selected_preferred
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    source = Namespace("http://id.nlm.nih.gov/mesh/")
    target = Namespace(web_app.config["TARGET_NS"])
    vocab = Namespace(web_app.config["TRX_NS_VOCAB"])
    for key, value in {
        "TARGET_LANG": "cs",
        "SOURCE_NS_VOCAB": str(source) + "vocab#",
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
    concept = source.M000001
    graph = Graph()
    existing = {
        "preferred": target["00000000-0000-0000-0000-000000000001"],
        "synonym": target["00000000-0000-0000-0000-000000000002"],
    }
    for role, uri in existing.items():
        relation = vocab.preferredTerm if role == "preferred" else vocab["term"]
        graph.add((concept, relation, uri))
        graph.add((uri, vocab.prefLabel, Literal("Existing " + role, lang="cs")))
    original = set(graph)

    def snapshot(*args):
        return {
            "terms": [
                {
                    "rt": str(uri),
                    "ttype": ttype,
                    "prefLabel": str(graph.value(uri, vocab.prefLabel)),
                    "lang": "cs",
                }
                for relation, ttype in (
                    (vocab.preferredTerm, "B"),
                    (vocab["term"], "N"),
                )
                for uri in graph.objects(concept, relation)
            ]
        }

    monkeypatch.setattr(routes.mtu, "getParamsForAudit", snapshot)
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "Updated")
    sent = []
    audits = []

    def post(url, **kwargs):
        update = kwargs["data"].decode("utf-8")
        parseUpdate(update)
        sent.append(update)
        graph.update(update)
        return SimpleNamespace(status_code=204, close=lambda: None)

    monkeypatch.setattr(routes.sparql.requests, "post", post)
    monkeypatch.setattr(
        routes, "_record_rdf_change", lambda **kwargs: audits.append(kwargs) or True
    )
    data = {
        "action": "update",
        "concept": str(concept),
        "label": "Test concept",
        "form_changed": "true",
        "prefTermNew": selected_preferred,
    }
    labels = {
        "preferred": "Existing preferred",
        "synonym": "Existing synonym",
        "duplicate": "biolink",
        "protein": "Protein",
    }
    labels[duplicate_existing] = "Biolink"
    for row, label in labels.items():
        data[f"{row}___rowid"] = row
        data[f"{row}___prefLabel"] = label
        data[f"{row}___lexicalTag"] = "NON"
        if row in existing:
            data[f"{row}___turi"] = str(existing[row])

    response = web_client.post("/update_concept/dui:D000001/pref:M000001", data=data)

    allowed = not (
        duplicate_existing == "preferred" and selected_preferred == "protein"
    )
    assert response.status_code == 302
    assert len(sent) == int(allowed)
    assert len(audits) == int(allowed)
    if allowed:
        assert {str(label) for label in graph.objects(None, vocab.prefLabel)} == {
            "Existing preferred",
            "Existing synonym",
            "Protein",
        }
        preferred = list(graph.objects(concept, vocab.preferredTerm))
        assert len(preferred) == 1
        assert str(graph.value(preferred[0], vocab.prefLabel)) == (
            "Protein" if selected_preferred == "protein" else "Existing preferred"
        )
        skipped = existing[duplicate_existing]
        assert set(graph.triples((skipped, None, None))) == {
            triple for triple in original if triple[0] == skipped
        }
        new_terms = json.loads(audits[0]["params"])["new"]["terms"]
        assert {term["prefLabel"] for term in new_terms} == {
            "Existing preferred",
            "Existing synonym",
            "Protein",
        }
    else:
        assert set(graph) == original
    with web_client.session_transaction() as session:
        warnings = [
            message
            for category, message in session.get("_flashes", [])
            if category == "warning" and "Duplicate terms" in message
        ]
        assert any(
            "Biolink" in message and "biolink" in message for message in warnings
        )
        if not allowed:
            assert "preferred term" in warnings[0]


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
