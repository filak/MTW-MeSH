"""Worker lock ownership and failure recovery regressions."""

import pytest
from flask import Flask

from shared.utils import getLockFpath, getTempFpath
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
    services.exportData(export)
    assert lock.read_text(encoding="utf-8") == "other-owner"


def test_export_holds_lock_through_conversion(processing_app, monkeypatch):
    lock = getLockFpath("stats")

    def generate(path, lock_path, stat):
        assert lock_path == lock
        assert lock.exists()
        path.write_text("test input", encoding="utf-8")

    def convert(*args, **kwargs):
        assert lock.exists()
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(services, "backStatsProcess", generate)
    monkeypatch.setattr(services, "exportCsvFile", convert)
    with pytest.raises(RuntimeError, match="conversion failed"):
        services.exportData("training_base")
    assert not lock.exists()


@pytest.mark.parametrize("operation", ["stats", "lookup"])
def test_processing_failure_releases_lock(processing_app, monkeypatch, operation):
    lock = getLockFpath("stats")

    def fail(*args, **kwargs):
        assert lock.exists()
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
    assert not lock.exists()
