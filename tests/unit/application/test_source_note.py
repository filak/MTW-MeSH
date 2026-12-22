"""Source and scope note edits use the protected note route."""

import json

import pytest


@pytest.mark.parametrize(
    "old,new,changed,event",
    [
        ("", "New source", "true", "insert_sourceNote"),
        ("Old source", "New source", "true", "update_sourceNote"),
        ("Old source", "", "true", "delete_sourceNote"),
        ("Old source", "Old source", "false", None),
        ("", "", "true", None),
        ("", " \r\n ", "true", None),
        ("Old source", "Old source", "true", None),
        ("Old source", " Old  source\n", "true", None),
    ],
)
@pytest.mark.parametrize("propose", ["false", "true"])
def test_source_note_edit(
    web_client, web_app, account, monkeypatch, old, new, changed, event, propose
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setattr(
        routes.shared_sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{}]}},
    )
    owner = {"lockedBy": ""}
    monkeypatch.setattr(routes.sparql, "note_value", lambda *args: old)
    monkeypatch.setattr(routes.sparql, "parseDescriptor", lambda data: owner)
    calls = []
    audits = []
    monkeypatch.setattr(
        routes.sparql, "updateTriple", lambda **kwargs: calls.append(kwargs) or True
    )
    monkeypatch.setattr(
        routes.mdb,
        "addAudit",
        lambda *args, **kwargs: audits.append(kwargs) or {"status": "success"},
    )
    data = {
        "concept": "http://id.nlm.nih.gov/mesh/M000001",
        "label": "Test",
        "propose": propose,
        "source_note": new,
        "source_note_original": old,
        "source_note_changed": changed,
        "scnt_changed": "false",
        "scne_changed": "false",
    }
    path = "/update_scopenote/dui:D000001"
    assert web_client.post(path, data=data).status_code == 302
    if event:
        assert len(calls) == len(audits) == 1
        assert calls[0]["predicate"] == "sourceNote"
        assert calls[0]["lang"] == "fr"
        assert calls[0]["value"] == new
        assert calls[0]["insert"] == bool(new)
        assert audits[0]["event"] == event
        expected = "updated" if new else "deleted"
        assert audits[0]["tstate"] == ("pending" if propose == "true" else expected)
        assert json.loads(audits[0]["params"])["old"] == old
        assert json.loads(audits[0]["params"])["lang"] == "fr"
    else:
        assert calls == audits == []
    owner["lockedBy"] = "2___other"
    assert web_client.post(path, data=data).status_code == 302
    assert len(calls) == (2 if event else 0)


@pytest.mark.parametrize(
    "propose,translated,english_old,english,expected",
    [
        (
            "false",
            "",
            "Old",
            "New",
            [("delete_scopeNoteTrx", "deleted"), ("update_scopeNote", "updated")],
        ),
        (
            "false",
            "",
            "",
            "New",
            [("delete_scopeNoteTrx", "deleted"), ("insert_scopeNote", "updated")],
        ),
        (
            "true",
            "",
            "Old",
            "New",
            [("delete_scopeNoteTrx", "pending"), ("update_scopeNote", "pending")],
        ),
        (
            "false",
            "New",
            "Old",
            "",
            [("update_scopeNoteTrx", "updated"), ("delete_scopeNote", "deleted")],
        ),
    ],
)
def test_mixed_scope_note_audit_states(
    web_client,
    web_app,
    account,
    monkeypatch,
    propose,
    translated,
    english_old,
    english,
    expected,
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "CHAR_NORM_MAP", [])
    monkeypatch.setattr(routes, "_require_descriptor_edit", lambda dui: None)
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    monkeypatch.setattr(
        routes.sparql,
        "note_value",
        lambda uri, predicate, lang: english_old if lang == "en" else "Old",
    )
    monkeypatch.setattr(routes.sparql, "updateTriple", lambda **kwargs: True)
    data = {
        "concept": "http://id.nlm.nih.gov/mesh/M000001",
        "label": "Test",
        "propose": propose,
        "scnt_changed": "true",
        "scnt_original": "Old",
        "scnt": translated,
        "scne_changed": "true",
        "scne_original": english_old,
        "scne": english,
    }
    assert (
        web_client.post("/update_scopenote/dui:D000001", data=data).status_code == 302
    )
    with web_app.app_context():
        audits = routes.mdb.getAuditForItem("D000001")
    assert [(row["event"], row["tstate"]) for row in audits] == expected
