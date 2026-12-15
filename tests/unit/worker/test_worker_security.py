"""Worker lock ownership and failure recovery regressions."""

import json

import pytest
from flask import Flask

from mtw.locking import busy, exclusive
from shared.utils import getLockFpath, getStatsFpath, getTempFpath
from worker import services


@pytest.fixture
def processing_app(tmp_path):
    app = Flask(__name__, instance_path=str(tmp_path))
    (tmp_path / "_data/out").mkdir(parents=True)
    app.config.update(TEMP_DIR=str(tmp_path), TARGET_YEAR="2026")
    with app.app_context():
        yield app


@pytest.mark.parametrize("export", ["training_base", "umls", "umls_all", "umls_raw"])
def test_busy_export_preserves_existing_lock(processing_app, monkeypatch, export):
    lock = getLockFpath("stats")
    lock.write_text("other-owner", encoding="utf-8")

    def unexpected(*args, **kwargs):
        pytest.fail("A busy export must not process or convert data")

    monkeypatch.setattr(services, "backStatsProcess", unexpected)
    monkeypatch.setattr(services, "exportCsvFile", unexpected)
    with exclusive(lock):
        assert services.exportData(export) is False
    assert lock.read_text(encoding="utf-8") == "other-owner"


def test_export_holds_lock_through_conversion(processing_app, monkeypatch):
    lock = getLockFpath("stats")

    def generate(path, lock_path, stat):
        assert lock_path == lock
        assert busy(lock)
        path.write_text("test input", encoding="utf-8")

    def convert(*args, **kwargs):
        assert busy(lock)
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(services, "backStatsProcess", generate)
    monkeypatch.setattr(services, "exportCsvFile", convert)
    with pytest.raises(RuntimeError, match="conversion failed"):
        services.exportData("training_base")
    assert not busy(lock)


@pytest.mark.parametrize("operation", ["stats", "lookup"])
def test_processing_failure_releases_lock(processing_app, monkeypatch, operation):
    lock = getLockFpath("stats")

    def fail(*args, **kwargs):
        assert busy(lock)
        raise RuntimeError("processing failed")

    if operation == "stats":
        monkeypatch.setattr(services, "backStatsProcess", fail)

        def run():
            return services.startStats("actual", getTempFpath("actual"), lock)

    else:
        getTempFpath("lookups").write_text("{}", encoding="utf-8")
        monkeypatch.setattr(services, "getLookupJson", fail)

        def run():
            return services.exportLookup("js_all")

    with pytest.raises(RuntimeError, match="processing failed"):
        run()
    assert not busy(lock)


def test_english_only_statistics_write_initial_and_actual_files(
    processing_app, monkeypatch
):
    processing_app.config["TARGET_LANG"] = "cs"
    processing_app.config["REFRESH_AFTER"] = 60
    processing_app.config["SOURCE_NS"] = "http://id.nlm.nih.gov/mesh/"
    processing_app.config["TRX_NS_VOCAB"] = "http://www.medvik.cz/schema/mesh/vocab/#"
    queries = []

    def query(template, output):
        queries.append(template)
        bindings = []
        if template.startswith("stats/meshv_") or template == "stats/descriptor":
            bindings = [
                {
                    "p": {
                        "type": "uri",
                        "value": "http://id.nlm.nih.gov/mesh/vocab#preferredTerm",
                    },
                    "count": {"type": "literal", "value": "123"},
                }
            ]
        return {"head": {"vars": ["p", "count"]}, "results": {"bindings": bindings}}

    monkeypatch.setattr(services.sparql, "getSparqlData", query)
    services.refreshStats("all")
    initial = json.loads(getStatsFpath("initial").read_text(encoding="utf-8"))
    actual = json.loads(getStatsFpath("actual").read_text(encoding="utf-8"))
    assert initial["meshv_pref"] == {"preferredTerm": 123}
    translations = {
        "mesht_pref",
        "mesht_nonPref",
        "mesht_concept",
        "mesht_concept_terms",
        "mesht_scopeNote",
        "mesht_concept_scopeNote",
    }
    for data in (initial, actual):
        assert data["mesh_year"] == "2026"
        assert data["trx_lang"] == "cs"
        assert all(data[key] == {} for key in translations)
    assert all(queries.count("stats/" + key) == 2 for key in translations)
    assert not busy(getLockFpath("stats"))


def test_empty_duplicate_statistics_are_valid(processing_app, monkeypatch):
    processing_app.config["TARGET_LANG"] = "cs"
    monkeypatch.setattr(
        services.sparql,
        "getSparqlData",
        lambda *args, **kwargs: {
            "head": {"vars": ["trx", "ttype", "cnt"]},
            "results": {"bindings": []},
        },
    )
    services.refreshStats("duplicates")
    data = json.loads(getStatsFpath("duplicates").read_text(encoding="utf-8"))
    assert data["check_duplicates"] == []


@pytest.mark.parametrize("response", [None, {}])
def test_failed_statistics_query_does_not_publish_file(
    processing_app, monkeypatch, response
):
    processing_app.config["TARGET_LANG"] = "cs"
    monkeypatch.setattr(
        services.sparql, "getSparqlData", lambda *args, **kwargs: response
    )
    services.refreshStats("initial")
    assert not getStatsFpath("initial").exists()
    assert not busy(getLockFpath("stats"))
