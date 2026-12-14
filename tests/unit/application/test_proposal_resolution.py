"""Only one reviewer can resolve a pending translation proposal."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from application.modules import database as mdb
from application.modules.extensions import db
from application.modules.models import Audit


@pytest.fixture
def proposal(web_client, web_app, account, monkeypatch):
    from application.modules import utils

    snapshot = {
        "cui": "00000000-0000-0000-0000-000000000001",
        "sourceNote": "",
        "active": "true",
        "rel": "relatedConcept",
        "ntx": False,
        "terms": [{"prefLabel": "Label"}],
    }
    monkeypatch.setattr(utils, "getParamsForAudit", lambda *args: snapshot)
    assert web_client.post("/login/", data=account).status_code == 302
    with web_app.app_context():
        return mdb.addAudit(
            "author",
            event="insert_concept",
            dui="D000001",
            tstate="pending",
            params=json.dumps(
                {
                    "curi": web_app.config["TARGET_NS"] + snapshot["cui"],
                    "old": {},
                    "new": snapshot,
                }
            ),
        )["apid"]


def decision(apid: str, approved: str, note: str = "") -> dict:
    return {
        "dui": "D000001",
        "apid": apid,
        "approved": approved,
        "event": "insert_concept",
        "anote": note,
    }


@pytest.mark.parametrize(
    "first,second",
    [("true", "true"), ("true", "false"), ("false", "true"), ("false", "false")],
)
def test_concurrent_decisions(
    web_client, web_app, proposal, monkeypatch, first, second
):
    from application.modules import routes

    other = web_app.test_client()
    other.get("/login/")
    token = other.get_cookie(web_app.config["CSRF_COOKIE_NAME"])
    other.environ_base["HTTP_X_CSRFTOKEN"] = token.value
    admin = {"username": "admin", "password": "admin-test-password", "isadmin": "yes"}
    assert other.post("/login/", data=admin).status_code == 302
    with web_app.app_context():
        independent = mdb.addAudit(
            "author", event="update_concept", dui="D000001", tstate="pending"
        )["apid"]

    rollbacks = []
    monkeypatch.setattr(
        routes.sparql,
        "updateSparqlBatch",
        lambda *a, **kw: rollbacks.append(kw) or True,
    )
    ready, resume = Event(), Event()
    write = mdb.updateAuditResolved

    def pause_first_write(apid, **kwargs):
        if kwargs["note"] == "first":
            ready.set()
            assert resume.wait(10)
        return write(apid, **kwargs)

    monkeypatch.setattr(mdb, "updateAuditResolved", pause_first_write)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(
            web_client.post, "/update_audit/", data=decision(proposal, first, "first")
        )
        try:
            assert ready.wait(10)
            conflict = other.post(
                "/update_audit/", data=decision(proposal, second, "second")
            )
            assert conflict.status_code == 409
            assert (
                other.post(
                    "/update_audit/", data=decision(independent, "true")
                ).status_code
                == 302
            )
        finally:
            resume.set()
        assert request.result().status_code == 302

    assert (
        other.post("/update_audit/", data=decision(proposal, second)).status_code == 409
    )
    assert len(rollbacks) == (1 if first == "false" else 0)
    with web_app.app_context():
        row = mdb.getAuditRecord(proposal)
        assert row["tstate"] == ("approved" if first == "true" else "rejected")
        assert row["resolvedby"] == "reviewer"
        assert row["note"] == "first"
        assert mdb.getAuditRecord(independent)["tstate"] == "approved"


@pytest.mark.parametrize(
    "changes",
    [
        {"tstate": "updated"},
        {"tstate": "locked"},
        {"resolvedby": "other"},
        {"otype": "user"},
    ],
)
def test_ineligible_audit_cannot_trigger_rollback(
    web_client, web_app, proposal, monkeypatch, changes
):
    from application.modules import routes

    with web_app.app_context():
        db.session.execute(
            db.update(Audit).where(Audit.apid == proposal).values(**changes)
        )
        db.session.commit()
        original = mdb.getAuditRecord(proposal)
    monkeypatch.setattr(
        routes.sparql,
        "updateSparqlBatch",
        lambda *a, **kw: pytest.fail("Unexpected rollback"),
    )
    assert (
        web_client.post("/update_audit/", data=decision(proposal, "false")).status_code
        == 409
    )
    with web_app.app_context():
        assert mdb.getAuditRecord(proposal) == original


def test_conditional_update_rejects_stale_decision(
    web_client, web_app, proposal, monkeypatch
):
    write = mdb.updateAuditResolved

    def already_resolved(apid, **kwargs):
        assert write(apid, "approved", "other", "earlier decision") is None
        return write(apid, **kwargs)

    monkeypatch.setattr(mdb, "updateAuditResolved", already_resolved)
    assert (
        web_client.post("/update_audit/", data=decision(proposal, "true")).status_code
        == 409
    )
    with web_app.app_context():
        row = mdb.getAuditRecord(proposal)
        assert row["resolvedby"] == "other"
        assert row["note"] == "earlier decision"


def test_resolution_releases_lock_after_exception(web_client, proposal, monkeypatch):
    from application.modules import routes

    def fail(*args, **kwargs):
        raise RuntimeError("Rollback interrupted")

    monkeypatch.setattr(routes.sparql, "updateSparqlBatch", fail)
    with pytest.raises(RuntimeError, match="Rollback interrupted"):
        web_client.post("/update_audit/", data=decision(proposal, "false"))
    assert (
        web_client.post("/update_audit/", data=decision(proposal, "true")).status_code
        == 302
    )


def test_invalid_proposal_identifier(web_client, proposal):
    assert (
        web_client.post(
            "/update_audit/", data=decision("../invalid", "true")
        ).status_code
        == 400
    )


def test_ambiguous_proposal_cannot_change_rdf_or_commit_two_rows(
    web_client, web_app, proposal, monkeypatch
):
    from application.modules import routes

    with web_app.app_context():
        other = mdb.addAudit("author", event="insert_concept", tstate="pending")["apid"]
        db.session.execute(
            db.update(Audit).where(Audit.apid == other).values(apid=proposal)
        )
        db.session.commit()
        with pytest.raises(mdb.AuditConflict):
            mdb.updateAuditResolved(proposal, "approved", "reviewer")
        states = db.session.scalars(
            db.select(Audit.tstate).where(Audit.apid == proposal)
        )
        assert list(states) == ["pending", "pending"]

    monkeypatch.setattr(
        routes.sparql,
        "updateSparqlBatch",
        lambda *a, **kw: pytest.fail("Unexpected rollback"),
    )
    assert (
        web_client.post("/update_audit/", data=decision(proposal, "false")).status_code
        == 409
    )


def test_empty_resolver_and_descriptor_unlock(web_app, proposal):
    with web_app.app_context():
        db.session.execute(
            db.update(Audit).where(Audit.apid == proposal).values(resolvedby="")
        )
        db.session.commit()
        assert mdb.updateAuditResolved(proposal, "approved", "reviewer") is None
        assert mdb.getAuditRecord(proposal)["tstate"] == "approved"
        lock = mdb.addAudit("author", otype="descriptor", event="lock", tstate="locked")
        assert mdb.updateAuditResolved(lock["apid"], "unlocked", "reviewer") is None
        assert mdb.getAuditRecord(lock["apid"])["tstate"] == "unlocked"
