"""Search filters, query execution and cached navigation remain independent."""

import pytest


@pytest.fixture
def search_page(web_client, account, monkeypatch):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302
    rendered = {}
    cached = {}
    queries = []

    def render(template, **context):
        rendered.update(template=template, **context)
        return "page"

    def query(template, **kwargs):
        queries.append((template, kwargs))
        return {"results": {"bindings": []}}

    monkeypatch.setattr(routes, "render_template", render)
    monkeypatch.setattr(routes.cache, "get", cached.get)
    monkeypatch.setattr(routes.cache, "set", cached.__setitem__)
    monkeypatch.setattr(routes.cache, "delete", lambda key: cached.pop(key, None))
    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", query)
    monkeypatch.setattr(routes.sparql, "parseSparqlData", lambda data: data)
    return rendered, cached, queries


@pytest.mark.parametrize(
    "argument,key,value",
    [
        ("show", "sshow", "translated"),
        ("status", "sstatus", "active"),
        ("lang", "slang", "target"),
        ("scr", "scr", "yes"),
        ("qtp", "qtp", "notes"),
    ],
)
def test_filters_accept_allowed_values_and_preserve_them_on_invalid_input(
    web_client, search_page, argument, key, value
):
    assert (
        web_client.get("/search/", query_string={argument: f" {value} "}).status_code
        == 200
    )
    with web_client.session_transaction() as session:
        assert session[key] == value
    for invalid in ("invalid", "", " "):
        assert (
            web_client.get("/search/", query_string={argument: invalid}).status_code
            == 200
        )
        with web_client.session_transaction() as session:
            assert session[key] == value


def test_navigation_reuses_hits_without_repeating_stored_query(
    web_client, search_page, monkeypatch
):
    from application.modules import routes

    rendered, cached, queries = search_page
    hits = {"metadata": {"hits_cnt": 2}, "items": ["first", "second"]}
    monkeypatch.setattr(routes.sparql, "parseSparqlData", lambda data: hits)
    assert web_client.get("/search/?q=protein&lang=target").status_code == 200
    assert len(queries) == 1
    assert queries[0][1]["slang"] == "target"
    assert queries[0][1]["query"] == "protein"
    assert list(cached.values()) == [hits]
    assert web_client.get("/search/?tab=history").status_code == 200
    assert len(queries) == 1
    assert rendered["hits"] == hits
    assert rendered["hits_cnt"] == 2
    assert rendered["tab"] == "history"


def test_clear_removes_query_filters_descriptor_and_cached_hits(
    web_client, search_page
):
    rendered, cached, queries = search_page
    keys = ("q", "sshow", "sstatus", "slang", "scr", "qtp", "dui", "adui")
    with web_client.session_transaction() as session:
        for key in keys:
            session[key] = "previous"
        hits_key = "hits_" + str(session["userid"])
    cached[hits_key] = {"metadata": {"hits_cnt": 2}}
    assert (
        web_client.get("/search/do:clear?q=protein&show=translated").status_code == 200
    )
    with web_client.session_transaction() as session:
        assert all(key not in session for key in keys)
    assert not queries
    assert not cached
    assert rendered["hits"] == {}
    assert rendered["hits_cnt"] == 0


@pytest.mark.parametrize("data", [None, {}])
def test_backend_failure_preserves_cached_hits_and_returns_500(
    web_client, search_page, monkeypatch, data
):
    from application.modules import routes

    rendered, cached, queries = search_page
    with web_client.session_transaction() as session:
        hits_key = "hits_" + str(session["userid"])
    old_hits = {"metadata": {"hits_cnt": 2}}
    cached[hits_key] = old_hits
    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", lambda *a, **kw: data)
    assert web_client.get("/search/?q=protein").status_code == 500
    assert rendered["template"] == "errors/error_page.html"
    assert cached[hits_key] == old_hits


def test_empty_search_keeps_cached_hits_for_later_navigation(
    web_client, search_page, monkeypatch
):
    from application.modules import routes

    rendered, cached, queries = search_page
    with web_client.session_transaction() as session:
        hits_key = "hits_" + str(session["userid"])
    old_hits = {"metadata": {"hits_cnt": 2}}
    cached[hits_key] = old_hits
    monkeypatch.setattr(routes.sparql, "parseSparqlData", lambda data: {})
    assert web_client.get("/search/?q=protein").status_code == 200
    assert rendered["hits"] == {}
    assert rendered["hits_cnt"] == 0
    assert cached[hits_key] == old_hits
    with web_client.session_transaction() as session:
        assert ("warning", "Nothing found") in session["_flashes"]
