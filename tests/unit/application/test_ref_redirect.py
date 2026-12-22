import pytest
from flask import redirect, url_for


@pytest.mark.parametrize(
    ("referrer", "expected"),
    [
        ("/search/?q=a+b&q=a%26b#notes", "/search/?q=a+b&q=a%26b"),
        ("https://MTW.test/mesh/a%20b?tab=notes", "/mesh/a%20b?tab=notes"),
        ("http://mtw.test/search/", "/search/"),
        ("https://mtw.test", "/"),
    ],
)
def test_ref_redirect_preserves_local_location(web_app, referrer, expected):
    from application.modules.routes import ref_redirect

    with web_app.test_request_context(
        "/", base_url="https://mtw.test", headers={"Referer": referrer}
    ):
        assert redirect(ref_redirect()).location == expected


@pytest.mark.parametrize(
    "referrer",
    [
        None,
        "https://other.test/search/",
        "//other.test/search/",
        "https://mtw.test:8443/search/",
        "ftp://mtw.test/search/",
        "https://[invalid",
        "relative/path",
        "https://mtw.test//other.test",
        "/%2Fother.test",
        r"/\other.test",
        "/%5Cother.test",
        "/search/%0d%0a",
        "%2Fsearch/",
        "https:/search/",
    ],
)
def test_ref_redirect_falls_back_to_intro(web_app, referrer):
    from application.modules.routes import ref_redirect

    headers = {"Referer": referrer} if referrer else {}
    with web_app.test_request_context(
        "/", base_url="https://mtw.test", headers=headers
    ):
        assert redirect(ref_redirect()).location == url_for("intro")
