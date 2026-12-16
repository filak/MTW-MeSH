"""The SQL duplicate listing reads stored labels and preferred roles without RDF."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from shared.term_lookup import TermLookup


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.anchor = None
        self.span = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.anchor = dict(attrs=dict(attrs), text="", spans=[])
            self.links.append(self.anchor)
        elif tag == "span" and self.anchor is not None:
            self.span = dict(attrs=dict(attrs), text="")
            self.anchor["spans"].append(self.span)

    def handle_endtag(self, tag):
        if tag == "a":
            self.anchor = None
        if tag in {"a", "span"}:
            self.span = None

    def handle_data(self, data):
        if self.anchor is not None:
            self.anchor["text"] += data
        if self.span is not None:
            self.span["text"] += data


@pytest.fixture
def listing(web_client, web_app, account, monkeypatch):
    from application.modules import routes

    assert web_client.post("/login/", data=account).status_code == 302

    def reject_sparql(*args, **kwargs):
        raise AssertionError("The SQL listing must not query RDF")

    monkeypatch.setattr(routes.shared_sparql, "getSparqlData", reject_sparql)
    lookup = TermLookup(Path(web_app.instance_path), web_app.config)

    def row(
        label, term, descriptor, preferred="false", group="descriptors", concept="M1"
    ):
        return dict(
            group=group,
            lang=web_app.config["TARGET_LANG"],
            term="http://example.test/term/" + term,
            concept=web_app.config["SOURCE_NS"] + concept,
            descriptor=web_app.config["SOURCE_NS"] + descriptor,
            label=label,
            preferred=preferred,
        )

    lookup.rebuild(
        [
            row("adiuretin", "T1", "D001127"),
            row("adiuretin", "T1", "D001127", concept="M2"),
            row("Adiuretin", "T2", "D003894", preferred="true"),
            row("adiuretin", "T3", "Q000001", group="qualifiers"),
        ]
    )
    return web_client, lookup, row


def test_sql_listing_renders_stored_spellings_and_preferred_terms(listing):
    client, lookup, _ = listing
    before = lookup.path.read_bytes()
    response = client.get("/todo/list:duplicates_sql")
    assert response.status_code == 200
    parser = Links()
    parser.feed(response.text)
    links = [link for link in parser.links if link["attrs"].get("target") == "_blank"]
    search = next(
        link
        for link in links
        if link["attrs"].get("title") == "descriptors | Search for term"
    )
    assert parse_qs(urlsplit(search["attrs"]["href"]).query) == {
        "q": ['"adiuretin"'],
        "status": ["all"],
        "lang": ["all"],
    }
    assert " ".join(search["text"].split()) == "adiuretin 2"
    assert search["spans"][0]["attrs"]["class"] == "text-danger"
    descriptors = {
        link["attrs"]["href"]: link
        for link in links
        if link["attrs"].get("title") == "Show descriptor/qualifier"
    }
    assert list(descriptors) == ["/search/dui:D001127", "/search/dui:D003894"]
    assert (
        " ".join(descriptors["/search/dui:D001127"]["text"].split())
        == "adiuretin D001127"
    )
    preferred = descriptors["/search/dui:D003894"]["spans"]
    assert preferred[0]["attrs"]["class"] == "align-middle text-success"
    assert preferred[0]["text"].strip() == "Adiuretin"
    assert preferred[1]["attrs"]["class"] == "align-middle text-muted concept"
    assert lookup.path.read_bytes() == before
    with client.session_transaction() as session:
        assert session["tlist"] == "duplicates_sql"


def test_sql_listing_escapes_labels_and_keeps_qualifiers_separate(listing):
    client, lookup, row = listing
    lookup.rebuild(
        [
            row('<script>alert("x")</script>', "T1", "Q000001", group="qualifiers"),
            row(
                '<SCRIPT>alert("x")</SCRIPT>',
                "T2",
                "Q000002",
                preferred="true",
                group="qualifiers",
            ),
        ]
    )
    response = client.get("/todo/list:duplicates_sql")
    assert response.status_code == 200
    assert '<script>alert("x")</script>' not in response.text
    assert "&lt;script&gt;" in response.text
    assert 'class="text-warning"' in response.text
    assert "qualifiers | Search for term" in response.text


def test_sql_listing_with_no_duplicates(listing):
    client, lookup, _ = listing
    lookup.rebuild([])
    response = client.get("/todo/list:duplicates_sql")
    assert response.status_code == 200
    assert 'Results <small class="text-info">0</small>' in response.text


@pytest.mark.parametrize("state", ["missing", "pending"])
def test_sql_listing_rejects_unavailable_lookup(listing, state):
    client, lookup, _ = listing
    if state == "missing":
        lookup.path.unlink()
    else:
        lookup.mark_dirty(["M1"])
    response = client.get("/todo/list:duplicates_sql")
    assert response.status_code == 503
    assert "rebuild-lookup" in response.text


def test_sql_listing_requires_login(web_client):
    response = web_client.get("/todo/list:duplicates_sql")
    assert response.status_code == 302
    assert "/login/" in response.location
