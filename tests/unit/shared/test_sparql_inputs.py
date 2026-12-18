"""Exercise SPARQL boundaries without contacting a SPARQL server."""

from types import SimpleNamespace
import json
from pathlib import Path

import pytest
import requests
from flask import Flask, render_template
from rdflib import Graph, Literal, URIRef
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from werkzeug.exceptions import BadRequest

from shared import sparql
from shared.resources import register_shared_templates
from shared.sparql_terms import literal, resource

SOURCE = "http://id.nlm.nih.gov/mesh/"
TARGET = "http://example.test/mesh/"
CUSTOM = TARGET + "00000000-0000-0000-0000-000000000001"
PAYLOADS = [
    'A "quoted" label?',
    r"backslash\ and \" and \u0022",
    "line one\n# comment\r\nline two\tend",
    '"; }; DROP ALL; INSERT DATA { <urn:attack> <urn:p> "x',
    '""" triple quotes \\',
    'multiline\nending in a backslash and quote\\"',
    'multiline\nending in two quotes""',
    'multiline\n"""; }; DROP ALL; #',
    "Příliš žluťoučký kůň",
]


@pytest.fixture
def sparql_app(monkeypatch):
    from application.modules import term_lookup

    monkeypatch.setattr(term_lookup, "run_update", lambda write, *args: write())
    app = Flask(__name__)
    app.config.update(
        SOURCE_NS=SOURCE,
        SOURCE_NS_VOCAB=SOURCE + "vocab#",
        TARGET_NS=TARGET,
        TRX_NS_VOCAB="http://example.test/vocab/",
        TARGET_LANG="cs",
        DESC_NOTES=["annotation", "translatorsNote"],
        SPARQL_HOST="http://127.0.0.1:3030/",
        SPARQL_DATASET="mesh",
        MESH_RDF="http://example.test/sparql",
        CHAR_NORM_MAP=[],
    )
    register_shared_templates(app)
    with app.app_context():
        yield app


@pytest.fixture
def sent(monkeypatch):
    bodies = []

    def post(url, **kwargs):
        bodies.append(kwargs["data"].decode("utf-8"))
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"results": {"bindings": []}},
            close=lambda: None,
        )

    monkeypatch.setattr(requests, "post", post)
    return bodies


@pytest.mark.parametrize("text", PAYLOADS)
def test_literal_round_trips_as_one_rdf_value(sparql_app, text):
    graph = Graph().parse(
        data=f"<urn:s> <urn:p> {literal(text, 'cs')} .", format="turtle"
    )
    assert list(graph) == [(URIRef("urn:s"), URIRef("urn:p"), Literal(text, lang="cs"))]


@pytest.mark.parametrize("text", PAYLOADS)
def test_search_posts_one_literal_with_unchanged_lucene_syntax(sparql_app, sent, text):
    sparql.getSparqlData("search", query=text, slang="target")
    assert len(sent) == 1
    parseQuery(sent[0])
    assert literal(text) in sent[0]


@pytest.mark.parametrize("text", PAYLOADS)
@pytest.mark.parametrize("predicate", ["scopeNote", "sourceNote"])
def test_note_update_stores_exact_text_without_extra_updates(
    sparql_app, sent, text, predicate
):
    from application.modules.sparql import updateTriple

    assert updateTriple("note", uri=CUSTOM, predicate=predicate, value=text)
    assert len(parseUpdate(sent[0])["request"]) == 2
    # Turtle and SPARQL share RDF literal syntax. The Turtle parser preserves
    # tabs and literal backslash-u text, unlike RDFLib's SPARQL preprocessor.
    inserted = sent[0].split("INSERT DATA {", 1)[1].rsplit("}", 1)[0]
    graph = Graph().parse(
        data="@prefix mesht: <http://example.test/vocab/> . " + inserted + " .",
        format="turtle",
    )
    assert list(graph) == [
        (
            URIRef(CUSTOM),
            URIRef("http://example.test/vocab/" + predicate),
            Literal(text, lang="cs"),
        )
    ]


@pytest.mark.parametrize("value", ["New source", ""])
def test_source_note_update_preserves_other_languages(sparql_app, sent, value):
    from application.modules.sparql import updateTriple

    sparql_app.config["TARGET_LANG"] = "fr"
    subject = URIRef(CUSTOM)
    predicate = URIRef("http://example.test/vocab/sourceNote")
    graph = Graph()
    graph.add((subject, predicate, Literal("English source", lang="en")))
    graph.add((subject, predicate, Literal("Old source", lang="fr")))
    assert updateTriple(
        "note", uri=CUSTOM, predicate="sourceNote", value=value, insert=bool(value)
    )
    parseUpdate(sent[0])
    graph.update(sent[0])
    expected = {(subject, predicate, Literal("English source", lang="en"))}
    if value:
        expected.add((subject, predicate, Literal(value, lang="fr")))
    assert set(graph) == expected


@pytest.mark.parametrize("text", PAYLOADS)
def test_batch_term_update_preserves_label_and_lexical_tag(sparql_app, sent, text):
    from application.modules.sparql import updateSparqlBatch

    term = {
        "operation": "insert",
        "concept": SOURCE + "M0000001",
        "turi": CUSTOM,
        "rel": "preferredTerm",
        "prefLabel": text,
        "lexicalTag": text,
    }
    assert updateSparqlBatch("concept", term_list=[term])
    assert len(parseUpdate(sent[0])["request"]) == 4
    assert literal(text, "cs") in sent[0]
    assert literal(text) in sent[0]


@pytest.mark.parametrize("operation", ["delete", "upsert"])
def test_batch_preserves_legacy_czech_term_uri(sparql_app, sent, operation):
    from application.modules.sparql import updateSparqlBatch

    sparql_app.config["TARGET_NS"] = "http://mesh.medvik.cz/link/"
    uri = "http://mesh.medvik.cz/link/cze0074248"
    assert updateSparqlBatch(
        "concept",
        term_list=[
            dict(
                operation=operation,
                concept=SOURCE + "M000626136",
                turi=uri,
                rel="preferredTerm",
                prefLabel="Updated term",
            )
        ],
    )
    parseUpdate(sent[0])
    assert f"<{uri}>" in sent[0]


@pytest.mark.parametrize(
    "template,predicate", [("lock", "lock"), ("set_cpid", "mesht:identifier")]
)
def test_other_update_templates_serialize_values(
    sparql_app, sent, template, predicate, monkeypatch
):
    from application.modules.sparql import updateTriple

    text = PAYLOADS[3]
    graph = Graph()

    def readback(template, query, concept):
        graph.update(sent[-1])
        statement = render_template(
            "sparql/get_cpid.sparql", query=query, concept=concept
        )
        return json.loads(graph.query(statement).serialize(format="json"))

    monkeypatch.setattr("application.modules.sparql.getSparqlData", readback)
    assert updateTriple(template, uri=CUSTOM, predicate=predicate, value=text)
    parseUpdate(sent[0])
    assert literal(text) in sent[0]
    if template == "set_cpid":
        original = set(graph)
        assert not updateTriple(
            template, uri=CUSTOM, predicate=predicate, value="different"
        )
        graph.update(sent[-1])
        assert set(graph) == original


@pytest.mark.parametrize("text", PAYLOADS)
def test_batch_concept_note_is_one_literal(sparql_app, sent, text):
    from application.modules.sparql import updateSparqlBatch

    assert updateSparqlBatch(
        "concept",
        concept_list=[
            dict(
                operation="insert",
                concept=CUSTOM,
                dui="D000001",
                pref_concept=SOURCE + "M0000001",
                rel="relatedConcept",
                cnote=text,
                notrx="ok",
            )
        ],
    )
    assert len(parseUpdate(sent[0])["request"]) == 4
    assert literal(text, "en") in sent[0]


def test_batch_can_clear_notrx_without_changing_relationships(sparql_app, sent):
    from application.modules.sparql import updateSparqlBatch

    assert updateSparqlBatch(
        "concept",
        concept_list=[dict(operation="clear_notrx", concept=CUSTOM, notrx="ok")],
    )
    assert len(parseUpdate(sent[0])["request"]) == 1
    assert f"<{CUSTOM}> mesht:notTranslatable ?o" in sent[0]


def test_batch_can_set_notrx_and_remove_terms(sparql_app, sent):
    from application.modules.sparql import updateSparqlBatch

    assert updateSparqlBatch(
        "concept", concept_list=[dict(operation="set_notrx", concept=CUSTOM)]
    )
    assert len(parseUpdate(sent[0])["request"]) == 4
    graph = Graph().parse(
        data=f"""
        @prefix mesht: <http://example.test/vocab/> .
        <{SOURCE}M0000001> mesht:relatedConcept <{CUSTOM}> .
        <{CUSTOM}> mesht:preferredTerm <{TARGET}term1> ;
            mesht:term <{TARGET}term2> .
        <{TARGET}term1> mesht:prefLabel "First"@cs .
        <{TARGET}term2> mesht:prefLabel "Second"@cs .
        """,
        format="turtle",
    )
    graph.update(sent[0])
    assert set(graph) == {
        (
            URIRef(SOURCE + "M0000001"),
            URIRef("http://example.test/vocab/relatedConcept"),
            URIRef(CUSTOM),
        ),
        (
            URIRef(CUSTOM),
            URIRef("http://example.test/vocab/notTranslatable"),
            Literal(True),
        ),
    }


@pytest.mark.parametrize("operation", [None, "other"])
def test_batch_rejects_missing_or_unknown_concept_operation(
    sparql_app, sent, operation
):
    from application.modules.sparql import updateSparqlBatch

    with pytest.raises(BadRequest):
        updateSparqlBatch(
            "concept", concept_list=[dict(operation=operation, concept=CUSTOM)]
        )
    assert sent == []


@pytest.mark.parametrize(
    "template",
    [
        "descriptor",
        "tree",
        "descriptor_view",
        "descriptor_view_trx",
        "descriptor_view_ag",
        "get_cpid",
    ],
)
def test_valid_read_templates_preserve_supported_identifiers(
    sparql_app, sent, template
):
    sparql.getSparqlData(template, query="D000001", concept=CUSTOM)
    parseQuery(sent[0])


@pytest.mark.parametrize(
    "value",
    [
        SOURCE + "D000001> . ?s ?p ?o #",
        SOURCE + r"D000001\u003e",
        TARGET + "not-a-uuid",
        TARGET + "cze007424",
        TARGET + "cze00742480",
        TARGET + "cze007424x",
        TARGET + "cze００７４２４８",
        TARGET + "cze0074248\n",
        TARGET + "cze0074248> . ?s ?p ?o #",
        "http://other.test/cze0074248",
        "http://other.test/D000001",
        CUSTOM + "\n",
    ],
)
def test_resource_rejects_invalid_structure_before_post(sparql_app, sent, value):
    from application.modules.sparql import updateTriple

    with pytest.raises(BadRequest):
        updateTriple("note", uri=value, predicate="scopeNote", value="Text")
    assert sent == []


@pytest.mark.parametrize(
    "template",
    [
        "descriptor",
        "tree",
        "concepts_terms",
        "descriptor_view",
        "descriptor_view_trx",
        "descriptor_view_ag",
    ],
)
def test_identifier_injection_cannot_reach_query_endpoint(sparql_app, sent, template):
    with pytest.raises(BadRequest):
        sparql.getSparqlData(template, query="D000001 . ?s ?p ?o #")
    assert sent == []


@pytest.mark.parametrize(
    "params",
    [
        {"predicate": "unknown"},
        {"predicate": "scopeNote . ?s ?p ?o #"},
        {"lang": "cs; DROP ALL #"},
        {"template": "../concept"},
    ],
)
def test_update_options_are_checked_at_service_boundary(sparql_app, sent, params):
    from application.modules.sparql import updateTriple

    args = dict(template="note", uri=CUSTOM, predicate="scopeNote", value="Text")
    args.update(params)
    with pytest.raises(BadRequest):
        updateTriple(**args)
    assert sent == []


def test_batch_rejects_relationship_and_operation_injection(sparql_app, sent):
    from application.modules.sparql import updateSparqlBatch

    for operation, rel in (("insert", "term; DROP ALL"), ("other", "term")):
        with pytest.raises(BadRequest):
            updateSparqlBatch(
                "concept",
                term_list=[
                    dict(
                        operation=operation,
                        rel=rel,
                        concept=CUSTOM,
                        turi=CUSTOM,
                        prefLabel="Text",
                    )
                ],
            )
    assert sent == []


def test_concept_filter_accepts_one_prefixed_resource_only(sparql_app, sent):
    sparql.getSparqlData("concepts_terms", query="D000001", concept="mesh:M0000001")
    parseQuery(sent[0])
    assert resource(SOURCE + "M0000001") in sent[0]
    sent.clear()
    with pytest.raises(BadRequest):
        sparql.getSparqlData(
            "concepts_terms", query="D000001", concept="mesh:M0000001), ?evil #"
        )
    assert sent == []


def test_external_query_rejects_namespace_year_injection(sparql_app, monkeypatch):
    from application.modules.sparql import getSparqlDataExt

    def reject_get(*args, **kwargs):
        pytest.fail("Invalid year must not reach the external endpoint")

    monkeypatch.setattr(requests, "get", reject_get)
    with pytest.raises(BadRequest):
        getSparqlDataExt("D000001", "tsv", year="2026/> SELECT * {} #")


def test_tree_input_cannot_escape_a_literal_or_comment(sparql_app, sent):
    text = "A\n} UNION { ?s ?p ?o } #"
    sparql.getSparqlData("tree-browse", query=text, top="A")
    parseQuery(sent[0])
    assert literal(text) in sent[0]
    assert not any("{{" in line for line in sent[0].splitlines())


@pytest.mark.parametrize(
    "params",
    [
        {"top": "A\nSELECT * {}"},
        {"tn": "A01; DROP ALL"},
        {"otype": "Descriptor ?s ?p ?o"},
    ],
)
def test_tree_structure_is_validated_before_post(sparql_app, sent, params):
    with pytest.raises(BadRequest):
        sparql.getSparqlData("tree-browse", query="A01 OR A02", **params)
    assert sent == []


def test_normalization_does_not_add_or_remove_sparql_escaping(sparql_app):
    from application.modules.utils import sanitize_input, sanitize_text_query

    text = r'A? "quoted" \\ path'
    assert sanitize_input(text) == text
    assert sanitize_text_query(text) == text


def test_invalid_input_returns_http_400(sparql_app, sent):
    @sparql_app.route("/query/<identifier>")
    def query(identifier):
        sparql.getSparqlData("descriptor", query=identifier)
        return "OK"

    response = sparql_app.test_client().get("/query/D000001%20.%20?s?p?o")
    assert response.status_code == 400
    assert sent == []


def test_all_templates_compile_with_registered_filters(sparql_app):
    for name in sparql_app.jinja_env.list_templates():
        if name.startswith("sparql/"):
            sparql_app.jinja_env.get_template(name)
    query = render_template(
        "sparql/descriptor_view.sparql",
        query="D000001",
        year="2025",
        official=True,
        otype="Qualifier",
    )
    parseQuery(query)


@pytest.mark.parametrize(
    ("report", "term_namespace", "language", "case_sensitive"),
    [
        ("todo_duplicates", "mesht", "cs", True),
        ("todo_duplicates_eng", "meshv", "en", False),
    ],
)
@pytest.mark.parametrize("record_type", ["TopicalDescriptor", "Qualifier"])
@pytest.mark.parametrize(
    ("first_label", "second_label", "duplicate"),
    [
        ("Adiuretin", "adiuretin", True),
        ("Žluč", "žluč", True),
        ("adiuretin", "adiuretin", True),
        ("Adiuretin", "Adiuretin", True),
        ("žluč", "zluc", False),
    ],
)
def test_todo_duplicates_groups_labels_with_report_case_rules(
    sparql_app,
    report,
    term_namespace,
    language,
    case_sensitive,
    record_type,
    first_label,
    second_label,
    duplicate,
):
    if case_sensitive:
        duplicate = first_label == second_label
    other_type = (
        "Qualifier" if record_type == "TopicalDescriptor" else "TopicalDescriptor"
    )
    graph = Graph().parse(
        data=f"""
        @prefix mesh: <{SOURCE}> .
        @prefix meshv: <{SOURCE}vocab#> .
        @prefix mesht: <http://example.test/vocab/> .
        mesh:D1 a meshv:{record_type} ; meshv:identifier "D1" ;
            meshv:preferredConcept mesh:M1 .
        mesh:D2 a meshv:{record_type} ; meshv:identifier "D2" ;
            meshv:concept mesh:M2 .
        mesh:D3 a meshv:{other_type} ; meshv:identifier "D3" ;
            meshv:preferredConcept mesh:M3 .
        mesh:M1 {term_namespace}:preferredTerm mesh:T1 .
        mesh:M2 {term_namespace}:term mesh:T2 .
        mesh:M3 {term_namespace}:preferredTerm mesh:T3 .
        mesh:T1 {term_namespace}:prefLabel "{first_label}"@{language} .
        mesh:T2 {term_namespace}:prefLabel "{second_label}"@{language} .
        mesh:T3 {term_namespace}:prefLabel "{first_label}"@{language} .
        """,
        format="turtle",
    )
    query = render_template(f"sparql/reports/{report}.sparql")
    parseQuery(query)
    rows = list(graph.query(query))
    assert len(rows) == int(duplicate)
    if duplicate:
        row = rows[0].asdict()
        assert str(row["trx"]) == (
            first_label if case_sensitive else first_label.lower()
        )
        assert str(row["ttype"]) == (
            "qualifiers" if record_type == "Qualifier" else "descriptors"
        )
        assert int(row["cnt"]) == 2
        assert set(str(row["ids"]).split("~")) == {"D1", "D2"}


@pytest.mark.parametrize("target_lang", ["cs", "fr", "de"])
def test_adview_preserves_hierarchy_and_separate_language_terms(
    sparql_app, target_lang
):
    from application.modules.descriptor_view import parse_adview

    sparql_app.config["TARGET_LANG"] = target_lang
    graph = Graph().parse(
        data=f"""
        @prefix mesh: <{SOURCE}> .
        @prefix meshv: <{SOURCE}vocab#> .
        @prefix mesht: <http://example.test/vocab/> .
        mesh:D004232 meshv:preferredConcept mesh:M1 ;
            meshv:annotation "Descriptor annotation"@en ;
            meshv:concept mesh:M1, mesh:M2 ; mesht:concept <{CUSTOM}> .
        mesh:M1 meshv:scopeNote "English note"@en ;
            mesht:scopeNote "Target note"@{target_lang}, "Other note"@it ;
            meshv:preferredTerm mesh:T1 ; meshv:term mesh:T1, mesh:T2 ;
            mesht:preferredTerm <{TARGET}cze0074248> ;
            mesht:term <{TARGET}cze0074249> .
        mesh:T1 meshv:prefLabel "Diuretics"@en .
        mesh:T2 meshv:prefLabel "Diuretic"@en .
        <{TARGET}cze0074248> mesht:prefLabel "Target preferred"@{target_lang},
            "Other preferred"@it .
        <{TARGET}cze0074249> mesht:prefLabel "Target synonym"@{target_lang},
            "Other synonym"@it .
        <{CUSTOM}> mesht:scopeNote "Custom English note"@en ;
            mesht:preferredTerm <{TARGET}custom-term> .
        <{TARGET}custom-term> mesht:prefLabel "Custom target term"@{target_lang} .
        """,
        format="turtle",
    )
    query = render_template("sparql/descriptor_view_ag.sparql", query="D004232")
    data = json.loads(graph.query(query).serialize(format="json"))
    view = parse_adview(data)
    assert view.startswith(
        'descriptor:\n  id: D004232\n  preferredConceptId: "' + SOURCE + 'M1"\n'
        "\nconcepts:\n"
    )
    assert "annotation" not in view
    assert "Descriptor annotation" not in view
    assert f"""  - id: "{SOURCE}M1"
    preferredConcept: true

    preferredTerm:
      en: Diuretics
      {target_lang}: Target preferred

    nonPreferredTerms:
      en:
        - Diuretic
      {target_lang}:
        - Target synonym

    scopeNote:
      en: >-
        English note
      {target_lang}: >-
        Target note
""" in view
    assert f"""  - id: "{SOURCE}M2"
    preferredConcept: false

    preferredTerm:
      en: null
      {target_lang}: null

    nonPreferredTerms:
      en: []
      {target_lang}: []

    scopeNote:
      en: null
      {target_lang}: null
""" in view
    assert "        Custom English note\n" in view
    assert f"      {target_lang}: Custom target term\n" in view
    assert "Other note" not in view
    assert "Other preferred" not in view
    assert "Other synonym" not in view
    if target_lang != "cs":
        assert "      cs:" not in view
    assert view.count("    preferredConcept: false\n") == 2
    assert view.count("        - Diuretic\n") == 1
    assert parse_adview({"results": {"bindings": []}}) is None
    # Repeated endpoint bindings must not repeat terms in the formatted output.
    data["results"]["bindings"] *= 2
    assert parse_adview(data) == view


def test_adview_does_not_invent_a_missing_descriptor(sparql_app):
    query = render_template("sparql/descriptor_view_ag.sparql", query="D004232")
    assert list(Graph().query(query)) == []


def test_descriptor_modal_escapes_dview(sparql_app):
    from jinja2 import FileSystemLoader

    sparql_app.jinja_env.loader = FileSystemLoader(
        Path(__file__).resolve().parents[3] / "src/application/templates"
    )
    html = render_template(
        "modals/show-desc-view.html",
        dui="D004232",
        descriptor={"labels": {"en": "Diuretics"}},
        dview="Existing descriptor view\ndescriptor:\n  id: </pre><script>alert(1)</script>\n",
    )
    assert "Existing descriptor view" in html
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "descriptor:\n  id:" in html


@pytest.mark.parametrize(
    "label", ["null", "true", "Yes", "a: b", "a # b", "a\nb", "", "a ", " a"]
)
def test_adview_quotes_ambiguous_yaml_labels(sparql_app, label):
    from application.modules.descriptor_view import parse_adview

    row = {
        key: {"value": val}
        for key, val in {
            "descriptor": SOURCE + "D004232",
            "preferredConcept": "concept-1",
            "concept": "concept-1",
            "conceptPreferred": "true",
            "term": "term-1",
            "termPreferred": "true",
            "labelEn": label,
            "scopeEn": "First line\nSecond line\n",
        }.items()
    }
    view = parse_adview({"results": {"bindings": [row]}})
    assert "      en: " + json.dumps(label) + "\n" in view
    assert '      en: "First line\\nSecond line\\n"\n' in view
    assert "annotation" not in view
