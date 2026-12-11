"""Authority link defaults follow the configured application root."""

import configparser

import pytest
from flask import Flask

from shared import utils


@pytest.mark.parametrize("root", ["/mtw", "/custom", "/nested/mesh/", "/", ""])
@pytest.mark.parametrize("override", [None, "https://example.org/link/%s"])
def test_authority_link_uses_application_root_unless_overridden(
    monkeypatch, root, override
):
    conf = configparser.ConfigParser(interpolation=None)
    conf.read_dict(
        {
            "appconf": {
                "CACHING": "{}",
                "SESSIONS": "{}",
                "TARGET_YEAR": "2026",
                "PREV_YEAR_DEF": "2025",
                "PREV_YEARS": "2025",
                "REVISED_AFTER": "2026-01-01",
                "CREATED_AFTER": "2026-01-01",
                "GCSP": "{}",
            },
            "sparqlconf": {
                "TARGET_LANG": "fr",
                "TARGET_NS": "https://example.org/mesh/",
            },
            "flowconf": {"ROLES": "viewer", "DESC_NOTES": "", "TRX_NOTES": ""},
        }
    )
    if override is not None:
        conf.set("appconf", "AUT_LINK", override)
    monkeypatch.setattr(utils, "loadJsonFile", lambda *args: {})
    monkeypatch.setattr(utils, "readDataTsv", lambda *args: [])
    app = Flask(__name__)
    app.config["APPLICATION_ROOT"] = root

    with app.app_context():
        settings = utils.getLocalConfValue(conf)

    expected = override or f"{root.rstrip('/')}/search/ui:%s"
    assert settings is not None
    assert settings["AUT_LINK"] % "D012345" == expected % "D012345"
