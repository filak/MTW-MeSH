"""Report RDF changes and audit failures to the editor."""

import pytest


@pytest.fixture
def edit_client(web_client, web_app, monkeypatch):
    from application.modules import routes

    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)
    monkeypatch.setattr(routes.mtu, "getParamsForAudit", lambda *args: {"terms": []})
    monkeypatch.setattr(routes.mtu, "getTermList", lambda *args: [])
    monkeypatch.setattr(routes.mtu, "getAuditDetail", lambda *args: "change")
    monkeypatch.setattr(
        routes.sparql, "updateSparqlBatch", lambda *args, **kwargs: True
    )
    monkeypatch.setattr(routes.sparql, "updateTriple", lambda **kwargs: True)
    monkeypatch.setattr(routes.sparql, "note_value", lambda *args: "")
    return web_client


@pytest.fixture
def change_client(edit_client, account):
    assert edit_client.post("/login/", data=account).status_code == 302
    return edit_client


@pytest.mark.parametrize("propose", ["false", None, "invalid", "true"])
def test_contributor_changes_always_require_review(
    edit_client, web_app, propose, monkeypatch
):
    from application.modules import database as mdb
    from application.modules import sparql

    def current(uri, predicate, lang):
        if predicate == "sourceNote":
            return ""
        return "Old note" if lang == "en" else "Old translation"

    monkeypatch.setattr(sparql, "note_value", current)

    with web_app.app_context():
        mdb.addUser("author", "Test", "Author", "test-password", "contributor")
    login = {"username": "author", "password": "test-password"}
    assert edit_client.post("/login/", data=login).status_code == 302
    fields = {"concept": "http://id.nlm.nih.gov/mesh/M000001", "label": "Test"}
    if propose is not None:
        fields["propose"] = propose
    concept = edit_client.post(
        "/update_concept/dui:D000001/pref:M000001",
        data={**fields, "action": "update", "form_changed": "true"},
    )
    assert concept.status_code == 302
    notes = edit_client.post(
        "/update_scopenote/dui:D000001",
        data={
            **fields,
            "source_note_changed": "true",
            "source_note": "New source",
            "scnt_changed": "true",
            "scnt_original": "Old translation",
            "scnt": "",
            "scne_changed": "true",
            "scne_original": "Old note",
            "scne": "New note",
        },
    )
    assert notes.status_code == 302
    with web_app.app_context():
        rows = mdb.getAuditForItem("D000001")
    assert [(row["event"], row["tstate"]) for row in rows] == [
        ("update_concept", "pending"),
        ("insert_sourceNote", "pending"),
        ("delete_scopeNoteTrx", "pending"),
        ("update_scopeNote", "pending"),
    ]
    with edit_client.session_transaction() as session:
        assert len(session["_flashes"]) == 4
        for category, message in session["_flashes"]:
            assert category == "info"
            assert message.startswith("Proposed: ")


@pytest.mark.parametrize(
    "path,fields,event",
    [
        (
            "update_concept/dui:D000001/pref:M000001",
            {"action": "update", "form_changed": "true"},
            "update_concept",
        ),
        (
            "update_note/dui:D000001",
            {
                "predicate": "annotation",
                "tnote_changed": "true",
                "tnote": "New",
                "tnote_original": "Old",
            },
            "update_note",
        ),
        (
            "update_scopenote/dui:D000001",
            {"source_note_changed": "true", "source_note": "New"},
            "insert_sourceNote",
        ),
        (
            "update_scopenote/dui:D000001",
            {"scnt_changed": "true", "scnt": "", "scnt_original": "Old"},
            "delete_scopeNoteTrx",
        ),
        (
            "update_scopenote/dui:D000001",
            {"scne_changed": "true", "scne": "New", "scne_original": "Old"},
            "update_scopeNote",
        ),
    ],
)
def test_rdf_audit_failure_replaces_success_alert(
    change_client, monkeypatch, path, fields, event
):
    from application.modules import routes

    monkeypatch.setitem(change_client.application.config, "DESC_NOTES", ["annotation"])
    monkeypatch.setattr(
        routes.sparql,
        "note_value",
        lambda uri, predicate, lang: (
            "Old" if predicate in ("scopeNote", "annotation") else ""
        ),
    )
    monkeypatch.setattr(routes.mdb, "_write", lambda statement: "Database error")
    data = {
        "concept": "http://id.nlm.nih.gov/mesh/M000001",
        "label": "Test",
        "propose": "true",
        "scnt_changed": "false",
        "scne_changed": "false",
        **fields,
    }
    assert change_client.post("/" + path, data=data).status_code == 302
    with change_client.session_transaction() as session:
        assert session["_flashes"] == [
            (
                "danger",
                f"RDF changed for D000001 ({event}), but the audit record was not saved. "
                "Contact an administrator.",
            )
        ]


@pytest.mark.parametrize("action", ["lock", "unlock"])
def test_descriptor_lock_audit_failure(change_client, monkeypatch, action):
    from application.modules import routes

    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *a, **k: {"results": {"bindings": [{}]}},
    )
    monkeypatch.setattr(routes.sparql, "parseDescriptor", lambda data: {})
    monkeypatch.setattr(routes.mdb, "getAuditLocked", lambda dui: {"apid": "test"})
    monkeypatch.setattr(routes.mdb, "_write", lambda statement: "Database error")
    response = change_client.post(
        "/update_clipboard/dui:D000001", data={"action": action}
    )
    assert response.status_code == 302
    with change_client.session_transaction() as session:
        [(category, message)] = session["_flashes"]
        assert category == "danger"
        assert f"D000001 ({action})" in message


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
def test_note_alert(change_client, field, message, delete, propose, monkeypatch):
    from application.modules import sparql

    monkeypatch.setattr(sparql, "note_value", lambda *args: "Old note")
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
        (
            "warning",
            "Cannot confirm the change to Source note. Reload the page and check the note.",
        )
        if note
        else ("danger", "Operation FAILED for Concept : " + concept)
    )
    with change_client.session_transaction() as session:
        assert session["_flashes"] == [expected]
