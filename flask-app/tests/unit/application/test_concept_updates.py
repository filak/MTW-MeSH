"""Regressions for concept edits through the real SPARQL update boundary."""

from types import SimpleNamespace

import pytest
from rdflib.plugins.sparql.parser import parseUpdate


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
    monkeypatch.setattr(routes.mtu, "getParamsForAudit", lambda *args: {})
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
