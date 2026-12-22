import json

import pytest
from flask import session


@pytest.mark.parametrize("action", ["add", "append"])
def test_clipboard_duplicate_and_eviction(web_app, monkeypatch, action):
    from application.modules import routes

    params = {"selected": {"D1": "one"}, "selected_check": ["D1"]}
    writes = []
    monkeypatch.setitem(web_app.config, "CLIPBOARD_SIZE", 1)
    monkeypatch.setattr(routes.mtu, "get_uparams", lambda uid: params)
    monkeypatch.setattr(
        routes.mdb,
        "updateUserParams",
        lambda uid, data: writes.append(json.loads(data)),
    )
    monkeypatch.setattr(routes, "ref_redirect", lambda: "/")
    for dui, label in [("D1", "duplicate"), ("D2", "two")]:
        data = {"action": action, "label": label, dui + "___append": label}
        with web_app.test_request_context("/", method="POST", data=data):
            session.update(userid=1, uname="editor", ugroup="editor")
            assert routes._update_clipboard(dui).status_code == 302
    assert writes == [{"selected": {"D2": "two"}, "selected_check": ["D2"]}]
