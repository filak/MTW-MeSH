"""Validate local configuration without instance files or services."""

import configparser
from datetime import datetime, timezone

import pytest
from flask import Flask

from shared import utils


@pytest.fixture
def local_config(monkeypatch):
    conf = configparser.ConfigParser(interpolation=None)
    conf.read_string("""
[appconf]
CACHING = {}
SESSIONS = {}
TARGET_YEAR = 2027
PREV_YEAR_DEF = 2026
PREV_YEARS = 2026
REVISED_AFTER = 2025-01-01
CREATED_AFTER = 2025-01-01
GCSP = {}
[sparqlconf]
TARGET_LANG = fr
TARGET_NS = http://example.test/mesh/
[flowconf]
ROLES = editor
DESC_NOTES = scopeNote
TRX_NOTES = translatorsNote
[worker]
""")
    monkeypatch.setattr(utils, "loadJsonFile", lambda *a, **k: {})
    monkeypatch.setattr(utils, "readDataTsv", lambda *a, **k: [])
    monkeypatch.setattr(utils, "getCharMap", lambda *a, **k: {})
    with Flask(__name__).app_context():
        yield conf


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, "public"),
        ("public", "public"),
        ("private", "private"),
        ("PRIVATE", "private"),
    ],
)
def test_worker_api_status(local_config, value, expected):
    if value is not None:
        local_config.set("worker", "API_STATUS", value)
    assert utils.getLocalConfValue(local_config)["API_STATUS"] == expected


@pytest.mark.parametrize("value", ["", "privte", "disabled"])
def test_invalid_worker_api_status_rejects_configuration(local_config, capsys, value):
    local_config.set("worker", "API_STATUS", value)
    assert utils.getLocalConfValue(local_config) is None
    assert "API_STATUS must be public or private" in capsys.readouterr().out


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("2026-12-13", datetime(2026, 12, 13, tzinfo=timezone.utc)),
        (" 2026-12-13 ", datetime(2026, 12, 13, tzinfo=timezone.utc)),
        ("2024-02-29", datetime(2024, 2, 29, tzinfo=timezone.utc)),
    ],
)
def test_new_after_loads_as_inclusive_utc_midnight(local_config, value, expected):
    if value is not None:
        local_config.set("appconf", "NEW_AFTER", value)
    settings = utils.getLocalConfValue(local_config)
    assert settings is not None
    assert settings["NEW_AFTER"] == expected


@pytest.mark.parametrize(
    "value",
    [
        "2026-13-01",
        "2026-02-29",
        "20261213",
        "2026-1-2",
        "2026-12-13T00:00:00",
        "2026/12/13",
        "not a date",
    ],
)
def test_invalid_new_after_rejects_configuration(local_config, capsys, value):
    local_config.set("appconf", "NEW_AFTER", value)
    assert utils.getLocalConfValue(local_config) is None
    assert "NEW_AFTER must use a valid YYYY-MM-DD date" in capsys.readouterr().out


@pytest.mark.parametrize("option", ["CACHING", "SESSIONS"])
def test_server_debug_options_cannot_be_enabled_by_json(local_config, option):
    local_config.set(
        "appconf", option, '{"DEBUG": true, "TEMPLATES_AUTO_RELOAD": true}'
    )
    values = utils.getLocalConfValue(local_config)
    assert "DEBUG" not in values
    assert "TEMPLATES_AUTO_RELOAD" not in values
