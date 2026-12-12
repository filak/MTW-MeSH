"""Export paths stay inside the instance regardless of legacy settings."""

import configparser
import sys

import pytest
from flask import Flask

from shared import utils


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("legacy_directory", [None, "F:/obsolete/exports"])
def test_exports_use_instance_out_directory(
    tmp_path, monkeypatch, frozen, legacy_directory
):
    app = Flask(__name__, instance_path=str(tmp_path / "host-instance"))
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "mtw-worker.exe"))
    monkeypatch.setattr(utils, "loadJsonFile", lambda *a, **k: {})
    monkeypatch.setattr(utils, "readDataTsv", lambda *a, **k: [])
    config = configparser.ConfigParser(interpolation=None)
    config.read_dict(
        {
            "appconf": {
                "CACHING": "{}",
                "SESSIONS": "{}",
                "GCSP": "{}",
                "TARGET_YEAR": "2026",
                "PREV_YEAR_DEF": "2025",
                "PREV_YEARS": "2025",
                "REVISED_AFTER": "2026-01-01",
                "CREATED_AFTER": "2026-01-01",
            },
            "sparqlconf": {"TARGET_LANG": "cs", "TARGET_NS": "https://example.test/"},
            "flowconf": {
                "ROLES": "viewer",
                "DESC_NOTES": "annotation",
                "TRX_NOTES": "annotation",
            },
        }
    )
    if legacy_directory:
        config["appconf"]["EXP_DIR"] = legacy_directory
        app.config["EXP_DIR"] = legacy_directory
    with app.app_context():
        settings = utils.getLocalConfValue(config)
        assert settings is not None
        assert "EXP_DIR" not in settings
        app.config.update(settings)
        expected = tmp_path / ("instance" if frozen else "host-instance") / "_data/out"
        assert (
            utils.getStatsFpath("training_base", ext="csv")
            == expected / "2026_training_base.csv"
        )
        assert (
            utils.getStatsFpath("actual", target_year="2025")
            == expected / "2025_actual.json"
        )
