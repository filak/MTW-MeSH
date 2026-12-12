"""Successful proposals use info alerts for every supported change."""

import pytest


@pytest.fixture
def change_client(web_client, web_app, account, monkeypatch):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)
    monkeypatch.setattr(routes.mdb, "addAudit", lambda *args, **kwargs: None)
    monkeypatch.setattr(routes.mtu, "getParamsForAudit", lambda *args: {})
    monkeypatch.setattr(routes.mtu, "getTermList", lambda *args: [])
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "change")
    monkeypatch.setattr(
        routes.sparql, "updateSparqlBatch", lambda *args, **kwargs: True
    )
    monkeypatch.setattr(routes.sparql, "updateTriple", lambda **kwargs: True)
    return web_client


@pytest.mark.parametrize("propose", ["true", "false", None])
@pytest.mark.parametrize(
    "action,notrx,message,category",
    [
        ("insert", False, "Concept CREATED : Fertility Rate", "info"),
        ("update", False, "Concept UPDATED : Fertility Rate", "success"),
        ("update", True, "Concept set as NOT Translatable : Fertility Rate", "warning"),
        ("delete", False, "Concept DELETED : Fertility Rate", "secondary"),
    ],
)
def test_concept_alert(change_client, action, notrx, message, category, propose):
    data = {
        "action": action,
        "concept": "http://example.test/mesh/cze0000001",
        "label": "Fertility Rate",
        "form_changed": "true",
    }
    if propose is not None:
        data["propose"] = propose
    if notrx:
        data["concept-notrx"] = "on"
    response = change_client.post("/update_concept/dui:D000001/pref:M000001", data=data)
    assert response.status_code == 302
    expected = (
        ("info", "Proposed: " + message) if propose != "false" else (category, message)
    )
    with change_client.session_transaction() as session:
        assert session["_flashes"] == [expected]


@pytest.mark.parametrize("propose", ["true", "false"])
@pytest.mark.parametrize("delete", [False, True])
@pytest.mark.parametrize(
    "field,message",
    [
        ("source_note", "Source note"),
        ("scnt", "ScopeNoteTrx"),
        ("scne", "English ScopeNote"),
    ],
)
def test_note_alert(change_client, field, message, delete, propose):
    data = {
        "concept": "http://id.nlm.nih.gov/mesh/M000001",
        "label": "Fertility Rate",
        "propose": propose,
        "source_note_changed": "false",
        "scnt_changed": "false",
        "scne_changed": "false",
        "scn_def": "Default note",
        field: "" if delete else "New note",
        field + "_original": "Old note",
        field + "_changed": "true",
    }
    assert (
        change_client.post("/update_scopenote/dui:D000001", data=data).status_code
        == 302
    )
    message += " DELETED" if delete else " UPDATED"
    expected = (
        ("info", "Proposed: " + message)
        if propose == "true"
        else ("secondary" if delete else "success", message)
    )
    with change_client.session_transaction() as session:
        assert session["_flashes"] == [expected]


@pytest.mark.parametrize("note", [False, True])
def test_failed_proposal_keeps_error_alert(change_client, monkeypatch, note):
    from application.modules import routes

    monkeypatch.setattr(
        routes.sparql, "updateSparqlBatch", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(routes.sparql, "updateTriple", lambda **kwargs: False)
    concept = "http://id.nlm.nih.gov/mesh/M000001"
    data = {
        "concept": concept,
        "label": "Fertility Rate",
        "propose": "true",
        "action": "update",
        "form_changed": "true",
        "source_note_changed": "true",
        "source_note": "New note",
        "scnt_changed": "false",
        "scne_changed": "false",
    }
    path = (
        "/update_scopenote/dui:D000001"
        if note
        else "/update_concept/dui:D000001/pref:M000001"
    )
    assert change_client.post(path, data=data).status_code == 302
    expected = (
        ("warning", "Update sourceNote FAILED for : " + concept)
        if note
        else ("danger", "Operation FAILED for Concept : " + concept)
    )
    with change_client.session_transaction() as session:
        assert session["_flashes"] == [expected]
