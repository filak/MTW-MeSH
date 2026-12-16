"""New preferred translations use audit additions and current RDF, without services."""

import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests
from flask import render_template, url_for
from rdflib import Graph, Literal, Namespace
from rdflib.namespace import RDF, RDFS
from rdflib.plugins.sparql.parser import parseQuery
from werkzeug.exceptions import BadRequest

from application.modules import database as mdb
from application.modules.extensions import db
from application.modules.models import Audit
from shared import sparql

SOURCE = Namespace("http://id.nlm.nih.gov/mesh/")
VOCAB = Namespace(str(SOURCE) + "vocab#")
TRANSLATION = Namespace("http://example.test/translation/")
NEW_LIST_CATEGORIES = [
    "Preferred",
    "nonPreferred",
    "ScopeNote",
    "nonPrefScopeNote",
    "nonPrefTermsPreferred",
    "nonPrefTermsNonPref",
]


@pytest.fixture
def audit_records(web_client, web_app):
    def add(records):
        with web_app.app_context():
            for record in records:
                values = dict(
                    userid=0,
                    username="test-author",
                    targetyear=2026,
                    event="update_concept",
                    otype="concept",
                    dui="D000001",
                    opid="M000001",
                    detail="NEW => Translation",
                    tstate="updated",
                    created=datetime(2020, 1, 1, tzinfo=timezone.utc),
                )
                values.update(record)
                db.session.add(Audit(**values))
            db.session.commit()

    return add


@pytest.fixture
def rdf(web_app, monkeypatch):
    monkeypatch.setitem(web_app.config, "SOURCE_NS_VOCAB", str(VOCAB))
    monkeypatch.setitem(web_app.config, "TRX_NS_VOCAB", str(TRANSLATION))
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    graph = Graph()
    sent = []

    def post(url, **kwargs):
        query = kwargs["data"].decode("utf-8")
        parseQuery(query)
        sent.append(query)
        data = json.loads(graph.query(query).serialize(format="json"))
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: data,
            close=lambda: None,
        )

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(
        sparql.mtu, "getSparqlEndpoint", lambda: "http://rdf.test/query"
    )

    def add(
        dui, label="English label", translation="Traduction", preferred=True, cui=None
    ):
        descriptor = SOURCE[dui]
        cui = cui or "M" + dui[1:]
        concept = SOURCE[cui]
        term = SOURCE["T" + cui[1:]]
        graph.add((descriptor, RDF.type, VOCAB.TopicalDescriptor))
        graph.add((descriptor, RDFS.label, Literal(label, lang="en")))
        relation = VOCAB.preferredConcept if preferred else VOCAB.concept
        graph.add((descriptor, relation, concept))
        if translation:
            graph.add((concept, TRANSLATION.preferredTerm, term))
            graph.add((term, TRANSLATION.prefLabel, Literal(translation, lang="fr")))
        return concept, term

    return graph, sent, add


def test_audit_lookup_includes_all_years_and_filters_event_state_and_duplicates(
    web_app, audit_records
):
    audit_records(
        [
            {},
            {},
            {"dui": "D000002", "tstate": "pending"},
            {"dui": "D000003", "tstate": "approved"},
            {"dui": "D000004", "targetyear": 2025},
            {"dui": "D000009", "event": "insert_scopeNoteTrx"},
            {"dui": "D000009", "event": "insert_concept"},
            {"dui": "D000009", "otype": "descriptor"},
            {"dui": "D000009", "tstate": "rejected"},
            {"dui": "D000009", "tstate": "deleted"},
            {"dui": "D000009", "detail": "nonPref/rel/trxNote updated"},
            {"dui": "D000009", "detail": "Existing translation edited"},
            {"dui": ""},
            {"dui": None},
        ]
    )
    with web_app.app_context():
        assert mdb.getNewlyTranslatedPreferredDuis() == [
            "D000001",
            "D000002",
            "D000003",
            "D000004",
        ]


def test_audit_lookup_orders_by_latest_addition_not_edits_or_approval(
    web_app, audit_records
):
    audit_records(
        [
            {"dui": "D000001", "created": datetime(2026, 1, 1, tzinfo=timezone.utc)},
            {"dui": "D000001", "created": datetime(2026, 1, 4, tzinfo=timezone.utc)},
            {
                "dui": "D000002",
                "created": datetime(2026, 1, 2, tzinfo=timezone.utc),
                "updated": datetime(2026, 2, 1, tzinfo=timezone.utc),
                "tstate": "approved",
            },
            {
                "dui": "D000002",
                "created": datetime(2026, 1, 6, tzinfo=timezone.utc),
                "detail": "Existing translation edited",
            },
            {
                "dui": "D000002",
                "created": datetime(2026, 1, 7, tzinfo=timezone.utc),
                "tstate": "rejected",
            },
            {"dui": "D000003", "created": datetime(2026, 1, 3, tzinfo=timezone.utc)},
            {"dui": "D000004", "created": datetime(2026, 1, 3, tzinfo=timezone.utc)},
        ]
    )
    with web_app.app_context():
        assert mdb.getNewlyTranslatedPreferredDuis() == [
            "D000001",
            "D000003",
            "D000004",
            "D000002",
        ]


def test_listing_displays_newest_translations_first(
    web_client, account, audit_records, rdf
):
    _, _, add = rdf
    audit_records(
        [
            {"dui": "D000001", "created": datetime(2026, 1, 1, tzinfo=timezone.utc)},
            {"dui": "D000002", "created": datetime(2026, 1, 3, tzinfo=timezone.utc)},
            {"dui": "D000003", "created": datetime(2026, 1, 2, tzinfo=timezone.utc)},
        ]
    )
    add("D000001", "Alpha oldest")
    add("D000002", "Zeta newest")
    add("D000003", "Middle translation")
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:Preferred")
    assert response.status_code == 200
    assert (
        response.text.index("Zeta newest")
        < response.text.index("Middle translation")
        < response.text.index("Alpha oldest")
    )


def test_listing_uses_current_preferred_translations(
    web_client, account, audit_records, rdf
):
    graph, sent, add = rdf
    audit_records([{}, {}, {"dui": "D000002"}, {"dui": "D000003"}])
    concept, term = add("D000001", "Current English label", "Current translation")
    graph.add((term, TRANSLATION.prefLabel, Literal("Wrong language", lang="cs")))
    add("D000002", "Removed translation", translation=None)
    add("D000003", "Nonpreferred concept", preferred=False)
    add("D000004", "No matching audit")
    graph.add((concept, TRANSLATION.notTranslatable, Literal(False)))
    assert web_client.post("/login/", data=account).status_code == 302
    with web_client.session_transaction() as session:
        session["tlist"] = "ScopeNote"
    response = web_client.get("/new/list:Preferred")
    assert response.status_code == 200
    assert "New translations" in response.text
    assert "Preferred concepts: preferred terms" in response.text
    assert "Current English label" in response.text
    assert "Current translation" in response.text
    for absent in (
        "Wrong language",
        "Removed translation",
        "Nonpreferred concept",
        "No matching audit",
    ):
        assert absent not in response.text
    assert len(sent) == 1
    assert "LIMIT 1000" in sent[0].upper()
    with web_client.application.test_request_context():
        assert url_for("search", dui="D000001") in response.text
    with web_client.session_transaction() as session:
        assert session["tlist"] == "ScopeNote"


@pytest.mark.parametrize("category", NEW_LIST_CATEGORIES)
def test_listing_requires_login(web_client, category):
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 302
    assert "/login/" in response.location


@pytest.mark.parametrize("category", ["customConcepts", "unknown"])
def test_listing_rejects_unsupported_categories(web_client, account, category):
    web_client.post("/login/", data=account)
    assert web_client.get("/new/list:" + category).status_code == 404


@pytest.mark.parametrize("category", NEW_LIST_CATEGORIES)
def test_empty_audit_listing_skips_rdf(web_client, account, rdf, category):
    _, sent, _ = rdf
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 200
    assert "New translations" in response.text
    assert "Results" in response.text
    assert sent == []


@pytest.mark.parametrize("category", NEW_LIST_CATEGORIES)
def test_rdf_failure_is_not_reported_as_empty_list(
    web_client, account, audit_records, monkeypatch, rdf, category
):
    from application.modules import routes

    audit_records(
        [
            {
                "params": nonpreferred_params(
                    new_terms=(
                        [added_term()] if category.startswith("nonPrefTerms") else None
                    )
                ),
                "event": (
                    "insert_scopeNoteTrx"
                    if category in ("ScopeNote", "nonPrefScopeNote")
                    else "update_concept"
                ),
            }
        ]
    )
    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", lambda *a, **k: None)
    web_client.post("/login/", data=account)
    assert web_client.get("/new/list:" + category).status_code == 503


@pytest.mark.parametrize(
    "template, query",
    [
        ("new_Preferred", ["D000001> } UNION { ?s ?p ?o } #"]),
        (
            "new_nonPreferred",
            [{"dui": "D000001> } UNION { ?s ?p ?o } #", "curi": str(SOURCE.M000001)}],
        ),
        (
            "new_nonPreferred",
            [{"dui": "D000001", "curi": str(SOURCE.M000001) + "> } #"}],
        ),
        (
            "new_ScopeNote",
            [{"dui": "D000001", "curi": str(SOURCE.M000001) + "> } #"}],
        ),
        (
            "new_nonPrefScopeNote",
            [{"dui": "D000001", "curi": str(SOURCE.M000001) + "> } #"}],
        ),
    ],
)
def test_listing_query_rejects_invalid_descriptor_ids(web_app, rdf, template, query):
    with web_app.test_request_context():
        with pytest.raises(BadRequest):
            render_template(
                "sparql/reports/" + template + ".sparql",
                query=query,
                lang="fr",
            )


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_stats_link_only_for_positive_new_preferred_terms(web_app, delta):
    with web_app.test_request_context():
        html = render_template(
            "snips/stats.html",
            initial={
                "date": "2026-01-01",
                "meshv_pref": {"preferredTerm": 10},
                "mesht_pref": {"preferredTerm": 2},
            },
            actual={"date": "2026-02-01", "mesht_pref": {"preferredTerm": 2 + delta}},
        )
        link = 'href="' + url_for("new_translations", tlist="Preferred") + '"'
    assert html.count(link) == (1 if delta > 0 else 0)


def nonpreferred_params(cui="M000001", old_terms=None, new_terms=None):
    return json.dumps(
        {
            "curi": str(SOURCE[cui]),
            "old": {"terms": [] if old_terms is None else old_terms},
            "new": {
                "terms": (
                    [{"ttype": "B", "prefLabel": "Translation", "lang": "fr"}]
                    if new_terms is None
                    else new_terms
                )
            },
        }
    )


def added_term(
    label: str = "Added synonym",
    tui: str = "T000101",
    lang: str = "fr",
    ttype: str = "N",
) -> dict[str, str]:
    return {"rt": str(SOURCE[tui]), "ttype": ttype, "prefLabel": label, "lang": lang}


def test_added_nonpreferred_terms_use_term_identity_and_latest_addition(
    web_app, audit_records, rdf, monkeypatch
):
    cutoff = datetime(2026, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setitem(web_app.config, "NEW_AFTER", cutoff)
    first, second = added_term(), added_term("Second synonym", "T000102")
    audit_records(
        [
            {"params": nonpreferred_params(new_terms=[first]), "created": cutoff},
            {"params": nonpreferred_params(new_terms=[first]), "created": cutoff},
            {
                "params": nonpreferred_params(
                    old_terms=[first], new_terms=[first, second]
                ),
                "created": cutoff + timedelta(days=1),
                "tstate": "pending",
                "targetyear": 2025,
            },
            {
                "params": nonpreferred_params(
                    old_terms=[first], new_terms=[added_term("Edited synonym")]
                ),
                "created": cutoff + timedelta(days=3),
            },
            {
                "dui": "D000002",
                "opid": "M000002",
                "params": nonpreferred_params("M000002", new_terms=[first]),
                "created": cutoff,
                "tstate": "approved",
            },
            {
                "params": nonpreferred_params(new_terms=[added_term(tui="T000103")]),
                "created": cutoff + timedelta(days=5),
                "tstate": "rejected",
            },
            {
                "params": nonpreferred_params(new_terms=[added_term(tui="T000104")]),
                "created": cutoff - timedelta(seconds=1),
            },
        ]
    )
    with web_app.app_context():
        assert mdb.getNewlyAddedNonPreferredTerms() == [
            {
                "dui": "D000001",
                "curi": str(SOURCE.M000001),
                "turi": str(SOURCE.T000102),
            },
            {
                "dui": "D000001",
                "curi": str(SOURCE.M000001),
                "turi": str(SOURCE.T000101),
            },
            {
                "dui": "D000002",
                "curi": str(SOURCE.M000002),
                "turi": str(SOURCE.T000101),
            },
        ]


@pytest.mark.parametrize(
    "params",
    [
        None,
        "not JSON",
        "[]",
        nonpreferred_params(new_terms=[added_term(ttype="B")]),
        nonpreferred_params(new_terms=[added_term(lang="en")]),
        nonpreferred_params(new_terms=[added_term(label=" ")]),
        nonpreferred_params(old_terms=[None], new_terms=[added_term()]),
        nonpreferred_params(
            old_terms=[added_term(ttype="B")], new_terms=[added_term()]
        ),
        nonpreferred_params("M000002", new_terms=[added_term()]),
        nonpreferred_params(
            new_terms=[{**added_term(), "rt": "https://invalid.test/T1"}]
        ),
        nonpreferred_params(new_terms=[{**added_term(), "rt": None}]),
    ],
)
def test_added_nonpreferred_terms_skip_edits_promotions_and_invalid_snapshots(
    web_app, audit_records, rdf, params
):
    audit_records([{"params": params}])
    with web_app.app_context():
        assert mdb.getNewlyAddedNonPreferredTerms() == []


def test_added_nonpreferred_terms_support_target_term_uris(web_app, audit_records, rdf):
    uri = web_app.config["TARGET_NS"] + "00000000-0000-0000-0000-000000000001"
    term = {**added_term(), "rt": uri}
    audit_records(
        [
            {"params": nonpreferred_params(new_terms=[term])},
            {
                "opid": "00000000-0000-0000-0000-000000000002",
                "params": nonpreferred_params(new_terms=[term]),
            },
        ]
    )
    with web_app.app_context():
        assert mdb.getNewlyAddedNonPreferredTerms() == [
            {"dui": "D000001", "curi": str(SOURCE.M000001), "turi": uri}
        ]


@pytest.mark.parametrize("one_snapshot", [True, False])
def test_added_nonpreferred_terms_limit_audit_rows_and_expanded_terms(
    web_app, audit_records, rdf, one_snapshot
):
    terms = [added_term(tui=f"T{100000 + index}") for index in range(1005)]
    if one_snapshot:
        audit_records([{"params": nonpreferred_params(new_terms=terms)}])
        expected = [term["rt"] for term in terms[:1000]]
    else:
        audit_records(
            [
                {
                    "params": nonpreferred_params(new_terms=[term]),
                    "created": datetime(2026, 1, 1, tzinfo=timezone.utc)
                    + timedelta(seconds=index),
                }
                for index, term in enumerate(terms)
            ]
        )
        expected = [term["rt"] for term in reversed(terms[5:])]
    with web_app.app_context():
        assert [
            item["turi"] for item in mdb.getNewlyAddedNonPreferredTerms()
        ] == expected


@pytest.mark.parametrize(
    "category, preferred",
    [("nonPrefTermsPreferred", True), ("nonPrefTermsNonPref", False)],
)
def test_added_nonpreferred_term_listings_show_each_added_term(
    web_client, account, audit_records, rdf, category, preferred
):
    graph, sent, add = rdf
    concept, source_term = add(
        "D000001",
        "Descriptor label",
        "Current preferred translation",
        preferred=preferred,
    )
    graph.add((concept, VOCAB.preferredTerm, source_term))
    graph.add(
        (source_term, VOCAB.prefLabel, Literal("English concept label", lang="en"))
    )
    records = []
    for index, label in enumerate(
        [
            "Older synonym",
            "Newer synonym",
            "Removed synonym",
            "Now preferred",
            "Wrong language",
        ],
        start=1,
    ):
        term = added_term(label, f"T00010{index}")
        records.append(
            {
                "params": nonpreferred_params(new_terms=[term]),
                "created": datetime(2026, 1, index, tzinfo=timezone.utc),
            }
        )
        if index != 3:
            predicate = TRANSLATION.preferredTerm if index == 4 else TRANSLATION["term"]
            graph.add((concept, predicate, SOURCE[f"T00010{index}"]))
            graph.add(
                (
                    SOURCE[f"T00010{index}"],
                    TRANSLATION.prefLabel,
                    Literal(label, lang="cs" if index == 5 else "fr"),
                )
            )
    # A translated term on a concept with the other role must not leak into this list.
    other, _ = add("D000002", "Wrong concept role", preferred=not preferred)
    graph.add((other, TRANSLATION["term"], SOURCE.T000106))
    graph.add(
        (
            SOURCE.T000106,
            TRANSLATION.prefLabel,
            Literal("Wrong-role synonym", lang="fr"),
        )
    )
    records.append(
        {
            "dui": "D000002",
            "opid": "M000002",
            "params": nonpreferred_params(
                "M000002", new_terms=[added_term("Wrong-role synonym", "T000106")]
            ),
        }
    )
    audit_records(records)
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 200
    rows = re.findall(r'<a\b[^>]*class="d-block"[^>]*>(.*?)</a>', response.text, re.S)
    assert len(rows) == 2
    for row, label in zip(rows, ["Newer synonym", "Older synonym"]):
        assert "English concept label" in row
        assert f" [ {label} ]" in row
        assert "M000001" in row
        assert "Current preferred translation" not in row
    checkbox_ids = re.findall(r'id="(customCheckAppend-[^"]+)"', response.text)
    assert len(checkbox_ids) == len(set(checkbox_ids)) == 2
    assert len(sent) == 1
    assert "LIMIT 1000" in sent[0].upper()


@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize(
    "category, key",
    [("nonPrefTermsPreferred", "mesht_pref"), ("nonPrefTermsNonPref", "mesht_nonPref")],
)
def test_stats_links_for_added_nonpreferred_terms(web_app, delta, category, key):
    with web_app.test_request_context():
        html = render_template(
            "snips/stats.html",
            initial={"date": "2026-01-01", key: {"term": 2}},
            actual={"date": "2026-02-01", key: {"term": 2 + delta}},
        )
        link = 'href="' + url_for("new_translations", tlist=category) + '"'
    assert html.count(link) == (1 if delta > 0 else 0)


@pytest.mark.parametrize("status", ["", "notpref"])
def test_added_nonpreferred_term_query_compiles_with_a_hard_limit(web_app, rdf, status):
    with web_app.test_request_context():
        rendered = render_template(
            "sparql/reports/new_nonPrefTerms.sparql",
            query=[
                {
                    "dui": "D000001",
                    "curi": str(SOURCE.M000001),
                    "turi": str(SOURCE.T000101),
                }
            ],
            lang="fr",
            status=status,
        )
    parsed = parseQuery(rendered)
    assert int(parsed[1]["limitoffset"]["limit"]) == 1000


@pytest.mark.parametrize("field", ["dui", "curi", "turi"])
def test_added_nonpreferred_term_query_rejects_invalid_resources(web_app, rdf, field):
    query = {"dui": "D000001", "curi": str(SOURCE.M000001), "turi": str(SOURCE.T000101)}
    query[field] += "> } #"
    with web_app.test_request_context(), pytest.raises(BadRequest):
        render_template(
            "sparql/reports/new_nonPrefTerms.sparql", query=[query], lang="fr"
        )


def test_nonpreferred_audit_lookup_uses_snapshots_and_latest_additions(
    web_app, audit_records, rdf
):
    audit_records(
        [
            {"params": nonpreferred_params(), "detail": "nonPref/rel/trxNote updated"},
            {
                "params": nonpreferred_params(),
                "created": datetime(2026, 1, 4, tzinfo=timezone.utc),
                "tstate": "pending",
            },
            {
                "opid": "M000003",
                "params": nonpreferred_params("M000003"),
                "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
                "tstate": "approved",
            },
            {
                "dui": "D000002",
                "opid": "M000002",
                "params": nonpreferred_params("M000002"),
                "created": datetime(2026, 1, 2, tzinfo=timezone.utc),
            },
            {"params": nonpreferred_params(), "tstate": "rejected"},
            {"params": nonpreferred_params(), "targetyear": 2025},
            {"params": nonpreferred_params(), "event": "insert_scopeNoteTrx"},
        ]
    )
    with web_app.app_context():
        assert mdb.getNewlyTranslatedNonPreferredConcepts() == [
            {"dui": "D000001", "curi": str(SOURCE.M000001)},
            {"dui": "D000001", "curi": str(SOURCE.M000003)},
            {"dui": "D000002", "curi": str(SOURCE.M000002)},
        ]


@pytest.mark.parametrize(
    "params",
    [
        None,
        "not JSON",
        "[]",
        "{}",
        json.dumps({"old": {}, "new": {}}),
        nonpreferred_params(
            old_terms=[{"ttype": "B", "prefLabel": "Old", "lang": "fr"}]
        ),
        nonpreferred_params(
            new_terms=[{"ttype": "N", "prefLabel": "Synonym", "lang": "fr"}]
        ),
        nonpreferred_params(
            new_terms=[{"ttype": "B", "prefLabel": "English", "lang": "en"}]
        ),
        nonpreferred_params(new_terms=[]),
        nonpreferred_params(new_terms=[None, "invalid"]),
        nonpreferred_params(old_terms=[None]),
        nonpreferred_params(
            old_terms=[{"ttype": "B", "prefLabel": "Missing language"}]
        ),
        nonpreferred_params("M000002"),
        json.dumps(
            {
                "curi": "http://example.test/mesh/00000000-0000-0000-0000-000000000001",
                "old": {"terms": []},
                "new": {"terms": [{"ttype": "B", "prefLabel": "Custom", "lang": "fr"}]},
            }
        ),
    ],
)
def test_nonpreferred_audit_lookup_excludes_edits_and_incomplete_snapshots(
    web_app, audit_records, rdf, params
):
    audit_records([{"params": params}])
    with web_app.app_context():
        assert mdb.getNewlyTranslatedNonPreferredConcepts() == []


def test_nonpreferred_listing_matches_concepts_and_sorts_newest_first(
    web_client, account, audit_records, rdf
):
    graph, _, add = rdf
    audit_records(
        [
            {"params": nonpreferred_params()},
            {"params": nonpreferred_params()},
            {
                "dui": "D000002",
                "opid": "M000002",
                "params": nonpreferred_params("M000002"),
                "created": datetime(2026, 1, 2, tzinfo=timezone.utc),
            },
            {"opid": "M000003", "params": nonpreferred_params("M000003")},
            {"opid": "M000005", "params": nonpreferred_params("M000005")},
            {
                "opid": "M000006",
                "params": nonpreferred_params("M000006"),
                "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
            },
        ]
    )
    add("D000001", "Alpha oldest", "Older addition", preferred=False)
    add("D000002", "Zeta newest", "Newest addition", preferred=False)
    add("D000001", "Alpha oldest", None, preferred=False, cui="M000003")
    add(
        "D000001",
        "Alpha oldest",
        "Unrelated translation",
        preferred=False,
        cui="M000004",
    )
    add("D000001", "Alpha oldest", "Preferred translation", cui="M000005")
    add(
        "D000001",
        "Alpha oldest",
        "Same descriptor addition",
        preferred=False,
        cui="M000006",
    )
    _, term = add("D000001", "Alpha oldest", None, preferred=False, cui="M000003")
    graph.add((term, TRANSLATION.prefLabel, Literal("Wrong language", lang="cs")))
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:nonPreferred")
    assert response.status_code == 200
    assert "Non-Preferred concepts: preferred terms" in response.text
    assert response.text.index("Newest addition") < response.text.index(
        "Older addition"
    )
    assert response.text.count("Older addition") == 1
    assert response.text.count('name="D000001___append"') == 2
    assert response.text.index("Same descriptor addition") < response.text.index(
        "Newest addition"
    )
    for cui in ("M000001", "M000006"):
        checkbox_id = "customCheckAppend-D000001-" + cui
        assert response.text.count('id="' + checkbox_id + '"') == 1
        assert 'for="' + checkbox_id + '"' in response.text
    for absent in ("Unrelated translation", "Preferred translation", "Wrong language"):
        assert absent not in response.text


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_stats_link_only_for_positive_new_nonpreferred_terms(web_app, delta):
    with web_app.test_request_context():
        html = render_template(
            "snips/stats.html",
            initial={"date": "2026-01-01", "mesht_nonPref": {"preferredTerm": 2}},
            actual={
                "date": "2026-02-01",
                "mesht_nonPref": {"preferredTerm": 2 + delta},
            },
        )
        link = 'href="' + url_for("new_translations", tlist="nonPreferred") + '"'
    assert html.count(link) == (1 if delta > 0 else 0)


@pytest.mark.parametrize("category", ["Preferred", "nonPreferred"])
def test_new_after_filters_additions_inclusively_before_sorting(
    web_client, web_app, account, audit_records, rdf, monkeypatch, category
):
    cutoff = datetime(2026, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setitem(web_app.config, "NEW_AFTER", cutoff)
    audit_records(
        [
            {
                "params": nonpreferred_params(),
                "created": datetime(
                    2026, 1, 1, 23, 59, 59, 999999, tzinfo=timezone.utc
                ),
                "updated": datetime(2026, 2, 1, tzinfo=timezone.utc),
                "tstate": "approved",
            },
            {
                "dui": "D000002",
                "opid": "M000002",
                "params": nonpreferred_params("M000002"),
                "created": cutoff,
            },
            {
                "dui": "D000003",
                "opid": "M000003",
                "params": nonpreferred_params("M000003"),
                "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
            },
            {
                "dui": "D000004",
                "opid": "M000004",
                "params": nonpreferred_params("M000004"),
                "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
                "targetyear": 2025,
            },
            {
                "dui": "D000006",
                "opid": "M000006",
                "params": nonpreferred_params("M000006"),
                "created": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
            {
                "dui": "D000006",
                "opid": "M000006",
                "params": nonpreferred_params(
                    "M000006",
                    old_terms=[{"ttype": "B", "prefLabel": "Old", "lang": "fr"}],
                ),
                "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
                "detail": "Existing translation edited",
            },
        ]
    )
    _, _, add = rdf
    preferred = category == "Preferred"
    for dui, label in (
        ("D000001", "Before cutoff"),
        ("D000002", "On cutoff"),
        ("D000003", "After cutoff"),
        ("D000004", "Earlier MeSH year"),
        ("D000006", "Old addition edited later"),
    ):
        add(dui, label, preferred=preferred)
    with web_app.app_context():
        if preferred:
            descriptors = mdb.getNewlyTranslatedPreferredDuis()
        else:
            descriptors = [
                item["dui"] for item in mdb.getNewlyTranslatedNonPreferredConcepts()
            ]
        assert descriptors == ["D000003", "D000004", "D000002"]
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 200
    assert (
        response.text.index("After cutoff")
        < response.text.index("Earlier MeSH year")
        < response.text.index("On cutoff")
    )
    for absent in ("Before cutoff", "Old addition edited later"):
        assert absent not in response.text


def test_scope_note_audit_lookup_filters_additions_and_orders_latest(
    web_app, audit_records, monkeypatch
):
    cutoff = datetime(2026, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setitem(web_app.config, "NEW_AFTER", cutoff)
    records = [
        {
            "created": datetime(2026, 1, 1, 23, 59, 59, 999999, tzinfo=timezone.utc),
            "updated": datetime(2026, 2, 1, tzinfo=timezone.utc),
        },
        {"dui": "D000002", "opid": "M000002", "created": cutoff},
        {"dui": "D000002", "opid": "M000002", "created": cutoff},
        {
            "dui": "D000002",
            "opid": "M000002",
            "created": datetime(2026, 1, 5, tzinfo=timezone.utc),
            "event": "update_scopeNoteTrx",
        },
        {
            "dui": "D000003",
            "opid": "M000003",
            "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
            "tstate": "pending",
        },
        {
            "dui": "D000004",
            "opid": "M000004",
            "created": datetime(2026, 1, 3, tzinfo=timezone.utc),
            "updated": datetime(2026, 2, 1, tzinfo=timezone.utc),
            "tstate": "approved",
        },
        {"dui": "D000009", "created": cutoff, "targetyear": 2025},
        {"dui": "D000009", "created": cutoff, "tstate": "rejected"},
        {"dui": "D000009", "created": cutoff, "tstate": "deleted"},
        {"dui": "D000009", "created": cutoff, "otype": "descriptor"},
        {"dui": "D000009", "created": cutoff, "event": "insert_scopeNote"},
        {"dui": "D000009", "created": cutoff, "event": "delete_scopeNoteTrx"},
        {"dui": "D000009", "created": cutoff, "event": "update_concept"},
        {"opid": "00000000-0000-0000-0000-000000000001", "created": cutoff},
        {"opid": "cze0074248", "created": cutoff},
        {"opid": None, "created": cutoff},
        {"dui": None, "created": cutoff},
        {"dui": "", "created": cutoff},
    ]
    audit_records([{"event": "insert_scopeNoteTrx", **record} for record in records])
    with web_app.app_context():
        assert mdb.getNewlyTranslatedScopeNoteConcepts() == [
            {"dui": "D000003", "curi": str(SOURCE.M000003)},
            {"dui": "D000004", "curi": str(SOURCE.M000004)},
            {"dui": "D000002", "curi": str(SOURCE.M000002)},
            {"dui": "D000009", "curi": str(SOURCE.M000001)},
        ]


@pytest.mark.parametrize(
    "category, preferred, list_title",
    [
        ("ScopeNote", True, "Preferred concepts: scope notes"),
        ("nonPrefScopeNote", False, "Non-Preferred concepts: scope notes"),
    ],
)
def test_scope_note_listing_checks_current_concept_language_and_order(
    web_client,
    web_app,
    account,
    audit_records,
    rdf,
    monkeypatch,
    category,
    preferred,
    list_title,
):
    cutoff = datetime(2026, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setitem(web_app.config, "NEW_AFTER", cutoff)
    records = [
        {"created": datetime(2026, 1, 3, tzinfo=timezone.utc)},
        {"created": datetime(2026, 1, 3, tzinfo=timezone.utc)},
        {
            "dui": "D000002",
            "opid": "M000002",
            "created": datetime(2026, 1, 4, tzinfo=timezone.utc),
            "targetyear": 2025,
        },
        {"dui": "D000003", "opid": "M000003", "created": cutoff},
        {"dui": "D000004", "opid": "M000004", "created": cutoff},
        {"dui": "D000005", "opid": "M000005", "created": cutoff},
        {
            "dui": "D000006",
            "opid": "M000006",
            "created": datetime(2026, 1, 5, tzinfo=timezone.utc),
        },
        {
            "dui": "D000007",
            "opid": "M000007",
            "created": datetime(2026, 1, 1, tzinfo=timezone.utc),
        },
        {"dui": "D000008", "opid": "M000008", "created": cutoff, "tstate": "rejected"},
    ]
    audit_records([{"event": "insert_scopeNoteTrx", **record} for record in records])
    graph, sent, add = rdf
    concept, _ = add(
        "D000001",
        "Alpha older scope note",
        "Current preferred term",
        preferred=preferred,
    )
    graph.add(
        (concept, TRANSLATION.scopeNote, Literal("Current translated note", lang="fr"))
    )
    concept, _ = add("D000002", "Zeta newer scope note", preferred=preferred)
    graph.add((concept, TRANSLATION.scopeNote, Literal("Newer note", lang="fr")))
    concept, _ = add("D000003", "Wrong concept role", preferred=not preferred)
    graph.add((concept, TRANSLATION.scopeNote, Literal("Wrong-role note", lang="fr")))
    if not preferred:
        graph.add((SOURCE.D000003, VOCAB.concept, concept))
    concept, _ = add(
        "D000003", "Wrong concept role", cui="M000030", preferred=preferred
    )
    graph.add(
        (concept, TRANSLATION.scopeNote, Literal("Unrelated preferred note", lang="fr"))
    )
    concept, _ = add("D000004", "Removed translation", preferred=preferred)
    graph.add((concept, VOCAB.scopeNote, Literal("English source note", lang="en")))
    concept, _ = add("D000005", "Wrong target language", preferred=preferred)
    graph.add((concept, TRANSLATION.scopeNote, Literal("Czech note", lang="cs")))
    concept, _ = add(
        "D000006",
        "Scope note without translated term",
        translation=None,
        preferred=preferred,
    )
    graph.add((concept, TRANSLATION.scopeNote, Literal("Independent note", lang="fr")))
    concept, _ = add("D000007", "Before date cutoff", preferred=preferred)
    graph.add((concept, TRANSLATION.scopeNote, Literal("Old note", lang="fr")))
    concept, _ = add("D000008", "Rejected addition", preferred=preferred)
    graph.add((concept, TRANSLATION.scopeNote, Literal("Rejected note", lang="fr")))
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 200
    assert "New translations - " + list_title in response.text
    assert "Current preferred term" in response.text
    assert response.text.count("Current preferred term") == 1
    assert (
        response.text.index("Scope note without translated term")
        < response.text.index("Zeta newer scope note")
        < response.text.index("Alpha older scope note")
    )
    for absent in (
        "Wrong concept role",
        "Removed translation",
        "Wrong target language",
        "Before date cutoff",
        "Rejected addition",
    ):
        assert absent not in response.text
    assert len(sent) == 1
    assert "LIMIT 1000" in sent[0].upper()


@pytest.mark.parametrize("preferred", [True, False])
@pytest.mark.parametrize("has_source_label", [True, False])
def test_scope_note_rows_identify_concepts_without_translated_terms(
    web_client, account, audit_records, rdf, preferred, has_source_label
):
    graph, _, add = rdf
    descriptors = ["D000001", "D000002" if preferred else "D000001"]
    audit_records(
        [
            {
                "event": "insert_scopeNoteTrx",
                "dui": dui,
                "opid": f"M00000{index}",
                "created": datetime(2026, 1, index, tzinfo=timezone.utc),
            }
            for index, dui in enumerate(descriptors, start=1)
        ]
    )
    for index, dui in enumerate(descriptors, start=1):
        concept, term = add(
            dui,
            "Shared descriptor label",
            translation=None if index == 1 else "Translated concept term",
            preferred=preferred,
            cui=f"M00000{index}",
        )
        graph.add((concept, VOCAB.preferredTerm, term))
        graph.add((term, VOCAB.prefLabel, Literal("Wrong source language", lang="fr")))
        if has_source_label:
            graph.add(
                (term, VOCAB.prefLabel, Literal(f"English concept {index}", lang="en"))
            )
        graph.add(
            (concept, TRANSLATION.scopeNote, Literal("Translated note", lang="fr"))
        )

    if not preferred:
        add("D000001", "Shared descriptor label", cui="M000010")
    web_client.post("/login/", data=account)
    category = "ScopeNote" if preferred else "nonPrefScopeNote"
    response = web_client.get("/new/list:" + category)
    assert response.status_code == 200
    rows = re.findall(r'<a\b[^>]*class="d-block"[^>]*>(.*?)</a>', response.text, re.S)
    assert len(rows) == 2
    # Newest first; preferred concepts use descriptor rows, other concepts show IDs.
    for row, index in zip(rows, [2, 1]):
        assert "Shared descriptor label" in row
        assert "Wrong source language" not in row
        if preferred:
            assert f"D00000{index}" in row
            assert f"M00000{index}" not in row
            assert "English concept" not in row
        elif has_source_label:
            assert f"English concept {index}" in row
        if not preferred:
            assert f"M00000{index}" in row
        assert ("Translated concept term" in row) == (index == 2)
    if preferred:
        audit_records([{"dui": "D000002"}])
        preferred_response = web_client.get("/new/list:Preferred")
        assert preferred_response.status_code == 200
        preferred_rows = re.findall(
            r'<a\b[^>]*class="d-block"[^>]*>(.*?)</a>', preferred_response.text, re.S
        )
        assert preferred_rows == [rows[0]]
    else:
        audit_records(
            [
                {
                    "opid": f"M00000{index}",
                    "params": nonpreferred_params(f"M00000{index}"),
                    "created": datetime(2026, 1, index, tzinfo=timezone.utc),
                }
                for index in (1, 2)
            ]
        )
        term_response = web_client.get("/new/list:nonPreferred")
        assert term_response.status_code == 200
        term_rows = re.findall(
            r'<a\b[^>]*class="d-block"[^>]*>(.*?)</a>', term_response.text, re.S
        )
        assert term_rows == [rows[0]]


@pytest.mark.parametrize("preferred_lang", [None, "fr", "cs"])
@pytest.mark.parametrize("nonpreferred_translated", [True, False])
def test_nonpreferred_scope_note_descriptor_color_uses_preferred_translation(
    web_client, account, audit_records, rdf, preferred_lang, nonpreferred_translated
):
    graph, _, add = rdf
    concept, _ = add(
        "D000001",
        "Descriptor name",
        translation="Nonpreferred translation" if nonpreferred_translated else None,
        preferred=False,
    )
    graph.add((concept, TRANSLATION.scopeNote, Literal("Translated note", lang="fr")))
    preferred_concept, term = add(
        "D000001", "Descriptor name", translation=None, cui="M000010"
    )
    if preferred_lang:
        graph.add((preferred_concept, TRANSLATION.preferredTerm, term))
        graph.add(
            (
                term,
                TRANSLATION.prefLabel,
                Literal("Preferred translation", lang=preferred_lang),
            )
        )
    audit_records([{"event": "insert_scopeNoteTrx"}])
    web_client.post("/login/", data=account)
    response = web_client.get("/new/list:nonPrefScopeNote")
    assert response.status_code == 200
    classes = re.findall(
        r'<span class="align-middle ([^"]*)">\s*Descriptor name', response.text
    )
    assert len(classes) == 1
    assert ("text-success" in classes[0]) == (preferred_lang == "fr")


@pytest.mark.parametrize("category", ["preferred", "nonpreferred", "scopenote"])
def test_audit_selections_have_a_hard_limit_and_keep_newest_first(
    web_app, audit_records, rdf, monkeypatch, category
):
    cutoff = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setitem(web_app.config, "NEW_AFTER", cutoff)
    records = []
    for index in range(1, 1006):
        cui = f"M{index:06d}"
        records.append(
            {
                "dui": f"D{index:06d}",
                "opid": cui,
                "created": cutoff + timedelta(seconds=index),
                "event": (
                    "insert_scopeNoteTrx"
                    if category == "scopenote"
                    else "update_concept"
                ),
                "params": nonpreferred_params(cui),
            }
        )
    # These must be excluded before they can consume the query limit.
    newest = records[-1]
    records.extend(
        {**newest, "created": cutoff - timedelta(seconds=1)} for _ in range(10)
    )
    records.extend({**newest, "tstate": "rejected"} for _ in range(10))
    audit_records(records)
    with web_app.app_context():
        if category == "preferred":
            result = mdb.getNewlyTranslatedPreferredDuis()
        else:
            lookup = (
                mdb.getNewlyTranslatedNonPreferredConcepts
                if category == "nonpreferred"
                else mdb.getNewlyTranslatedScopeNoteConcepts
            )
            result = [item["dui"] for item in lookup()]
    assert result == [f"D{index:06d}" for index in range(1005, 5, -1)]


@pytest.mark.parametrize("category", ["preferred", "nonpreferred", "scopenote"])
def test_duplicate_audit_rows_cannot_bypass_the_query_limit(
    web_app, audit_records, rdf, category
):
    record = {
        "event": "insert_scopeNoteTrx" if category == "scopenote" else "update_concept",
        "params": nonpreferred_params(),
        "created": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    audit_records(
        [record] * 1001
        + [
            {
                **record,
                "dui": "D000002",
                "opid": "M000002",
                "params": nonpreferred_params("M000002"),
                "created": datetime(2025, 1, 1, tzinfo=timezone.utc),
            }
        ]
    )
    with web_app.app_context():
        if category == "preferred":
            result = mdb.getNewlyTranslatedPreferredDuis()
        else:
            lookup = (
                mdb.getNewlyTranslatedNonPreferredConcepts
                if category == "nonpreferred"
                else mdb.getNewlyTranslatedScopeNoteConcepts
            )
            result = [item["dui"] for item in lookup()]
    # Snapshot validation and deduplication follow the bounded SQL selection.
    expected = ["D000001"] if category == "nonpreferred" else ["D000001", "D000002"]
    assert result == expected


@pytest.mark.parametrize(
    "template",
    ["new_Preferred", "new_nonPreferred", "new_ScopeNote", "new_nonPrefScopeNote"],
)
def test_listing_templates_compile_with_a_hard_result_limit(web_app, rdf, template):
    query = (
        ["D000001"]
        if template == "new_Preferred"
        else [{"dui": "D000001", "curi": str(SOURCE.M000001)}]
    )
    with web_app.test_request_context():
        web_app.jinja_env.get_template(f"sparql/reports/{template}.sparql")
        rendered = render_template(
            f"sparql/reports/{template}.sparql", query=query, lang="fr"
        )
    parsed = parseQuery(rendered)
    assert int(parsed[1]["limitoffset"]["limit"]) == 1000


@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize(
    "category, count_key",
    [("ScopeNote", "scopeNote"), ("nonPrefScopeNote", "scopeNoteX")],
)
def test_stats_link_only_for_positive_new_scope_notes(
    web_app, delta, category, count_key
):
    with web_app.test_request_context():
        html = render_template(
            "snips/stats.html",
            initial={"date": "2026-01-01", "mesht_scopeNote": {count_key: 2}},
            actual={"date": "2026-02-01", "mesht_scopeNote": {count_key: 2 + delta}},
        )
        link = 'href="' + url_for("new_translations", tlist=category) + '"'
    assert html.count(link) == (1 if delta > 0 else 0)
