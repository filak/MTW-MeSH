"""Automatic rollback must finish before an audit record is resolved."""

import json

import pytest

AUTOMATIC_EVENTS = [
    "delete_concept",
    "insert_concept",
    "delete_scopeNote",
    "delete_scopeNoteTrx",
    "insert_sourceNote",
    "update_sourceNote",
    "delete_sourceNote",
]


@pytest.mark.parametrize("event", AUTOMATIC_EVENTS)
@pytest.mark.parametrize("first_attempt_succeeds", [False, True])
def test_automatic_rejection_resolves_only_after_success(
    web_client, web_app, account, monkeypatch, event, first_attempt_succeeds
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    monkeypatch.setitem(web_app.config, "TARGET_LANG", "fr")
    params = {
        "curi": "http://id.nlm.nih.gov/mesh/M000001",
        "predicate": "sourceNote" if "sourceNote" in event else "scopeNote",
        "old": "" if event == "insert_sourceNote" else "Previous note",
        "new": "" if event.startswith("delete") else "New note",
        "rdf_verified": True,
        "lang": "en" if event == "delete_scopeNote" else "fr",
    }
    if event.endswith("_concept"):
        params["curi"] = "http://example.test/mesh/00000000-0000-0000-0000-000000000001"
        params["new"] = {
            "cui": params["curi"].rsplit("/", 1)[1],
            "sourceNote": "",
            "active": "true",
            "rel": "relatedConcept",
            "ntx": False,
            "terms": [{"prefLabel": "Label"}],
        }
        params["old"] = {}
        if event == "delete_concept":
            params["old"] = dict(params["new"])
            params["new"].update(active="false", dateDeleted="2026-01-01")
        monkeypatch.setattr(
            routes.mtu, "getParamsForAudit", lambda *args: params["new"]
        )
    else:
        monkeypatch.setattr(routes.sparql, "note_value", lambda *args: params["new"])
    with web_app.app_context():
        apid = routes.mdb.addAudit(
            "reviewer",
            event=event,
            dui="D000001",
            tstate="pending",
            params=json.dumps(params),
        )["apid"]
    outcome = {"success": first_attempt_succeeds}
    calls = []

    def rollback(*args, **kwargs):
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == "pending"
        assert not audit.get("resolvedby")
        calls.append(kwargs)
        return outcome["success"]

    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", rollback)
    monkeypatch.setattr(routes.sparql, "updateTriple", rollback)
    data = {
        "dui": "D000001",
        "apid": apid,
        "approved": "false",
        "event": event,
        "anote": "Review comment",
    }
    if event == "delete_concept":
        # A stale or changed form event must not skip the stored event's rollback.
        data["event"] = "update_concept"
    response = web_client.post("/update_audit/", data=data)
    assert response.status_code == 302
    assert len(calls) == 1
    if event in ("delete_concept", "insert_concept"):
        expected = "restore" if event == "delete_concept" else "delete"
        assert calls[0]["concept_list"] == [
            dict(concept=params["curi"], operation=expected)
        ]
    else:
        assert calls[0]["value"] == params["old"]
        assert calls[0]["predicate"] == params["predicate"]
        assert calls[0]["lang"] == params["lang"]
        assert calls[0]["insert"] == bool(params["old"])
    if not first_attempt_succeeds:
        with web_app.app_context():
            audit = routes.mdb.getAuditRecord(apid)
            assert audit["tstate"] == "pending"
            assert not audit.get("resolvedby")
        outcome["success"] = True
        assert web_client.post("/update_audit/", data=data).status_code == 302
        assert len(calls) == 2
    with web_app.app_context():
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == "rejected"
        assert audit["resolvedby"] == "reviewer"
        assert audit["note"] == "Review comment"


@pytest.mark.parametrize("event", AUTOMATIC_EVENTS)
def test_missing_rollback_snapshot_keeps_audit_unresolved(
    web_client, web_app, account, monkeypatch, event
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    with web_app.app_context():
        apid = routes.mdb.addAudit(
            "reviewer", event=event, dui="D000001", tstate="pending", params="{}"
        )["apid"]

    def unexpected(*args, **kwargs):
        pytest.fail("A missing rollback snapshot must not cause an RDF update")

    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", unexpected)
    monkeypatch.setattr(routes.sparql, "updateTriple", unexpected)
    assert (
        web_client.post(
            "/update_audit/",
            data={"dui": "D000001", "apid": apid, "approved": "false", "event": event},
        ).status_code
        == 302
    )
    with web_app.app_context():
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == "pending"
        assert not audit.get("resolvedby")


@pytest.mark.parametrize(
    "approved,event,expected_state",
    [("true", "delete_concept", "approved"), ("false", "update_concept", "rejected")],
)
def test_approval_and_manual_rejection_do_not_run_automatic_rollback(
    web_client, web_app, account, monkeypatch, approved, event, expected_state
):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    with web_app.app_context():
        apid = routes.mdb.addAudit(
            "reviewer", event=event, dui="D000001", tstate="pending", params=""
        )["apid"]

    def unexpected(*args, **kwargs):
        pytest.fail("This action must not run an automatic rollback")

    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", unexpected)
    monkeypatch.setattr(routes.sparql, "updateTriple", unexpected)
    response = web_client.post(
        "/update_audit/",
        data={"dui": "D000001", "apid": apid, "approved": approved, "event": event},
    )
    assert response.status_code == 302
    if expected_state == "rejected":
        from urllib.parse import parse_qs, urlsplit

        assert parse_qs(urlsplit(response.location).query) == {
            "tab": ["history"],
            "apid": [apid],
        }
    with web_app.app_context():
        audit = routes.mdb.getAuditRecord(apid)
        assert audit["tstate"] == expected_state
        assert audit["resolvedby"] == "reviewer"
