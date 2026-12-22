"""Translation writes use the persistent lookup and real generated SPARQL."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
import requests
from rdflib import Graph, Literal, Namespace
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from werkzeug.exceptions import Conflict

from shared.term_lookup import FIELDS, LookupUnavailable, TermLookup, render_query

pytestmark = pytest.mark.real_term_lookup
SOURCE = Namespace("http://id.nlm.nih.gov/mesh/")
VOCAB = Namespace("http://id.nlm.nih.gov/mesh/vocab#")
RDF = Namespace("http://www.w3.org/1999/02/22-rdf-syntax-ns#")


@pytest.fixture
def backend(web_client, web_app, account, monkeypatch):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    for key, value in dict(
        TARGET_LANG="cs",
        SOURCE_NS_VOCAB=str(VOCAB),
        SPARQL_HOST="http://example.test/",
        SPARQL_DATASET="mesh",
        CHAR_NORM_MAP=[],
    ).items():
        monkeypatch.setitem(web_app.config, key, value)
    target = Namespace(web_app.config["TARGET_NS"])
    translation = Namespace(web_app.config["TRX_NS_VOCAB"])
    state = SimpleNamespace(
        graph=Graph(), writes=[], fail_read=False, fail_write=False, pause=None
    )

    def add(dui, cui, label, index):
        descriptor, concept = SOURCE[dui], SOURCE[cui]
        term = target[f"00000000-0000-0000-0000-{index:012d}"]
        kind = VOCAB.Qualifier if dui.startswith("Q") else VOCAB.TopicalDescriptor
        state.graph.add((descriptor, RDF.type, kind))
        state.graph.add((descriptor, VOCAB.preferredConcept, concept))
        state.graph.add((concept, translation.preferredTerm, term))
        state.graph.add((term, translation.prefLabel, Literal(label, lang="cs")))
        return term

    state.descriptor_term = add("D000001", "M000001", "Descriptor", 1)
    state.qualifier_term = add("Q000001", "M000002", "Qualifier", 2)
    state.add = add
    state.lookup = TermLookup(Path(web_app.instance_path), web_app.config)

    def rows():
        with web_app.app_context():
            query = render_query(web_app.config)
            parseQuery(query)
            result = json.loads(state.graph.query(query).serialize(format="json"))
        return [
            {field: row[field]["value"] for field in FIELDS}
            for row in result["results"]["bindings"]
        ]

    state.rows = rows
    state.lookup.rebuild(rows())
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)

    def snapshot(dui, concept, cui):
        terms = []
        for relation, ttype in (
            (translation.preferredTerm, "B"),
            (translation["term"], "N"),
        ):
            for term in state.graph.objects(SOURCE[cui], relation):
                label = state.graph.value(term, translation.prefLabel)
                if label is not None:
                    terms.append(
                        dict(rt=str(term), ttype=ttype, prefLabel=str(label), lang="cs")
                    )
        return dict(
            terms=terms, ntx=False, cui=cui, label="Concept", rel="preferredConcept"
        )

    monkeypatch.setattr(routes.mtu, "getParamsForAudit", snapshot)
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "Updated")
    monkeypatch.setattr(routes, "_record_rdf_change", lambda **kwargs: True)

    def post(url, **kwargs):
        body = kwargs["data"].decode("utf-8")
        if "sparql-update" in kwargs["headers"]["Content-Type"]:
            parseUpdate(body)
            if state.pause:
                state.pause()
            state.writes.append(body)
            if state.fail_write:
                return SimpleNamespace(status_code=503, close=lambda: None)
            state.graph.update(body)
            return SimpleNamespace(status_code=204, close=lambda: None)
        if state.fail_read:
            raise requests.Timeout("Synthetic read timeout")
        parseQuery(body)
        result = json.loads(state.graph.query(body).serialize(format="json"))
        return SimpleNamespace(
            status_code=200,
            json=lambda: result,
            raise_for_status=lambda: None,
            close=lambda: None,
        )

    monkeypatch.setattr(requests, "post", post)
    state.translation = translation
    state.client = web_client
    state.app = web_app
    return state


def submit(state, labels, dui="D000001", preferred=0, extra_uris=None):
    qualifier = dui.startswith("Q")
    cui = "M000002" if qualifier else "M000001"
    fields = dict(
        action="update",
        concept=str(SOURCE[cui]),
        label="Concept",
        form_changed="true",
        prefTermNew=f"row{preferred}",
    )
    for index, label in enumerate(labels):
        fields[f"term{index}___rowid"] = f"row{index}"
        fields[f"term{index}___prefLabel"] = label
        fields[f"term{index}___lexicalTag"] = "NON"
    fields["term0___turi"] = str(
        state.qualifier_term if qualifier else state.descriptor_term
    )
    for index, uri in (extra_uris or {}).items():
        fields[f"term{index}___turi"] = str(uri)
    return state.client.post(f"/update_concept/dui:{dui}/pref:{cui}", data=fields)


def test_online_refresh_preserves_preferred_term_roles(backend):
    assert submit(backend, ["Descriptor", "Synonym"]).status_code == 302
    rows = backend.lookup.conflicts("descriptors", ["Descriptor", "Synonym"])
    assert {row["preferred"] for row in rows["Descriptor"]} == {"true"}
    assert {row["preferred"] for row in rows["Synonym"]} == {"false"}


@pytest.mark.parametrize(
    "dui,base,other",
    [("D000001", "Descriptor", "D000002"), ("Q000001", "Qualifier", "Q000002")],
)
def test_stored_conflicts_skip_only_conflicting_rows(backend, dui, base, other):
    backend.add(other, "M000003", "Biolink", 3)
    backend.lookup.rebuild(backend.rows())
    assert (
        submit(
            backend, [base, "biolink", "Protein", "Enzyme", "enzyme"], dui
        ).status_code
        == 302
    )
    group = "qualifiers" if dui.startswith("Q") else "descriptors"
    assert backend.lookup.conflicts(group, ["protein"])
    assert len(backend.lookup.conflicts(group, ["biolink"])["biolink"]) == 1
    assert not backend.lookup.conflicts(group, ["enzyme"])
    with backend.client.session_transaction() as session:
        messages = " ".join(
            message
            for category, message in session["_flashes"]
            if category == "warning"
        )
    assert (
        other in messages
        and "biolink" in messages
        and "Enzyme" in messages
        and "enzyme" in messages
    )


def test_same_label_is_allowed_in_the_other_group(backend):
    assert submit(backend, ["Descriptor", "qualifier"]).status_code == 302
    assert backend.lookup.conflicts("descriptors", ["Qualifier"])
    assert backend.lookup.conflicts("qualifiers", ["Qualifier"])


def test_skipped_rename_reserves_its_original_label(backend):
    term = Namespace(backend.app.config["TARGET_NS"])[
        "00000000-0000-0000-0000-000000000003"
    ]
    backend.graph.add((SOURCE.M000001, backend.translation["term"], term))
    backend.graph.add(
        (term, backend.translation.prefLabel, Literal("Retained", lang="cs"))
    )
    backend.add("D000002", "M000003", "Claimed", 4)
    backend.lookup.rebuild(backend.rows())
    assert (
        submit(
            backend,
            ["Descriptor", "claimed", "Retained", "Protein"],
            extra_uris={1: term},
        ).status_code
        == 302
    )
    assert str(backend.graph.value(term, backend.translation.prefLabel)) == "Retained"
    assert len(backend.lookup.conflicts("descriptors", ["Retained"])["Retained"]) == 1
    assert backend.lookup.conflicts("descriptors", ["Protein"])


def test_rename_and_delete_refresh_only_affected_concepts(backend):
    assert submit(backend, ["Renamed", "Protein"]).status_code == 302
    assert not backend.lookup.conflicts("descriptors", ["Descriptor"])
    protein = next(
        backend.graph.subjects(
            backend.translation.prefLabel, Literal("Protein", lang="cs")
        )
    )
    assert submit(backend, ["Renamed", ""], extra_uris={1: protein}).status_code == 302
    assert not backend.lookup.conflicts("descriptors", ["Protein"])
    assert backend.lookup.conflicts("qualifiers", ["Qualifier"])


def test_shared_term_deletion_and_restore_refresh_both_groups(backend):
    from application.modules.sparql import updateSparqlBatch

    backend.graph.set(
        (SOURCE.M000002, backend.translation.preferredTerm, backend.descriptor_term)
    )
    backend.lookup.rebuild(backend.rows())
    with backend.app.app_context():
        assert updateSparqlBatch(
            "concept",
            concept_list=[dict(operation="delete", concept=str(SOURCE.M000001))],
            dui="D000001",
        )
    assert not backend.lookup.conflicts("descriptors", ["Descriptor"])
    assert not backend.lookup.conflicts("qualifiers", ["Descriptor"])
    with backend.app.app_context():
        assert updateSparqlBatch(
            "concept",
            concept_list=[dict(operation="restore", concept=str(SOURCE.M000001))],
            dui="D000001",
        )
    assert backend.lookup.conflicts("descriptors", ["Descriptor"])
    assert backend.lookup.conflicts("qualifiers", ["Descriptor"])


@pytest.mark.parametrize("operation", ["delete", "purge", "set_notrx"])
@pytest.mark.parametrize(
    "dui,cui,group,label",
    [
        ("D000001", "M000001", "descriptors", "Descriptor"),
        ("Q000001", "M000002", "qualifiers", "Qualifier"),
    ],
)
def test_all_removal_paths_release_lookup_entries(
    backend, operation, dui, cui, group, label
):
    from application.modules.sparql import updateSparqlBatch

    with backend.app.app_context():
        assert updateSparqlBatch(
            "concept",
            concept_list=[
                dict(
                    operation=operation,
                    concept=str(SOURCE[cui]),
                    notrx="notrx" if operation == "set_notrx" else "ok",
                )
            ],
            dui=dui,
        )
    assert not backend.lookup.conflicts(group, [label])
    if operation == "delete":
        with backend.app.app_context():
            assert updateSparqlBatch(
                "concept",
                concept_list=[dict(operation="restore", concept=str(SOURCE[cui]))],
                dui=dui,
            )
        assert backend.lookup.conflicts(group, [label])


@pytest.mark.parametrize("failure", ["read", "write"])
def test_uncertain_update_stays_blocked_until_rebuild(backend, failure):
    setattr(backend, "fail_" + failure, True)
    assert submit(backend, ["Renamed"]).status_code == 302
    with pytest.raises(LookupUnavailable):
        backend.lookup.require_ready()
    assert submit(backend, ["Next"]).status_code == 503
    assert len(backend.writes) == 1
    setattr(backend, "fail_" + failure, False)
    backend.lookup.rebuild(backend.rows())
    assert submit(backend, ["Recovered"]).status_code == 302
    assert backend.lookup.conflicts("descriptors", ["Recovered"])


def test_concurrent_writer_cannot_check_a_stale_lookup(backend):
    from application.modules.sparql import updateSparqlBatch

    entered, finish = Event(), Event()
    backend.pause = lambda: (entered.set(), finish.wait(timeout=5))

    def first():
        with backend.app.app_context():
            return updateSparqlBatch(
                "concept",
                term_list=[
                    dict(
                        operation="upsert",
                        concept=str(SOURCE.M000001),
                        turi=str(backend.descriptor_term),
                        rel="preferredTerm",
                        prefLabel="Claimed",
                    )
                ],
                dui="D000001",
            )

    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(first)
        try:
            assert entered.wait(timeout=5)
            with backend.app.app_context(), pytest.raises(Conflict):
                updateSparqlBatch(
                    "concept",
                    term_list=[
                        dict(
                            operation="upsert",
                            concept=str(SOURCE.M000002),
                            turi=str(backend.qualifier_term),
                            rel="preferredTerm",
                            prefLabel="Claimed",
                        )
                    ],
                    dui="Q000001",
                )
        finally:
            finish.set()
        assert pending.result(timeout=10)


def test_pending_rollback_is_not_resolved_when_its_label_is_claimed(backend):
    from application.modules import database, sparql

    old_term = dict(
        rt=str(backend.descriptor_term), ttype="B", prefLabel="Descriptor", lang="cs"
    )
    with backend.app.app_context():
        assert sparql.updateSparqlBatch(
            "concept",
            concept_list=[dict(operation="set_notrx", concept=str(SOURCE.M000001))],
            dui="D000001",
        )
        apid = database.addAudit(
            "reviewer",
            userid=1,
            opid="M000001",
            dui="D000001",
            event="set_notrx",
            tstate="pending",
            params=json.dumps(
                dict(curi=str(SOURCE.M000001), old=dict(terms=[old_term], ntx=False))
            ),
        )["apid"]
    backend.add("D000002", "M000003", "descriptor", 3)
    backend.lookup.rebuild(backend.rows())
    before = len(backend.writes)
    response = backend.client.post(
        "/update_audit/",
        data=dict(
            dui="D000001",
            cui="M000001",
            event="set_notrx",
            apid=apid,
            approved="false",
            anote="Review",
        ),
    )
    assert response.status_code == 302
    assert len(backend.writes) == before
    with backend.app.app_context():
        audit = database.getAuditRecord(apid)
        assert audit["tstate"] == "pending" and not audit.get("resolvedby")
