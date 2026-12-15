"""Regression tests for the worker and shared source boundary."""

import ast
import gzip
import json
import shutil
import sys
from pathlib import Path

import pytest
from flask import Flask, has_app_context, render_template

from shared.auth import genApiToken
from shared.resources import register_shared_templates
from mtw.locking import busy
from shared.utils import getLockFpath, getStatsFpath, getTempFpath
from worker import services


@pytest.mark.parametrize(
    "status,expected", [("public", 200), ("private", 403), ("privte", 403)]
)
def test_worker_only_allows_anonymous_requests_in_public_mode(
    worker_factory, status, expected
):
    app = worker_factory()
    app.config["API_STATUS"] = status
    assert app.test_client().get("/test").status_code == expected


def test_factory_registers_routes_for_each_app(worker_factory):
    first = worker_factory()
    second = worker_factory()
    assert not has_app_context()
    for app in (first, second):
        client = app.test_client()
        assert client.get("/").text == "MTW Worker API"
        assert client.get("/test").status_code == 403
        token = genApiToken("test-key", salt="test-worker", data="localhost")
        response = client.get("/test", headers={"x-test-token": token})
        assert response.status_code == 200
        assert response.text == "MTW Worker API is NOT secured ! Debug: False"


def test_environment_cannot_enable_worker_debug(worker_factory, monkeypatch):
    monkeypatch.setenv("FLASK_DEBUG", "1")
    assert not worker_factory().debug


def test_factory_keeps_source_templates_and_instance(worker_factory):
    app = worker_factory()
    root = Path(__file__).resolve().parents[3]
    assert Path(app.instance_path) == root / "instance"
    assert app.template_folder is None
    assert (
        Path(app.blueprints["shared_templates"].template_folder)
        == root / "src/shared/templates"
    )
    with app.app_context():
        assert "SELECT" in render_template("sparql/stats/descriptor.sparql").upper()


def test_factory_keeps_frozen_resources(worker_factory, monkeypatch, tmp_path):
    template_source = Path(__file__).resolve().parents[3] / "src/shared/templates"
    shutil.copytree(template_source, tmp_path / "templates")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "mtw.exe"))
    app = worker_factory()
    assert (
        Path(app.blueprints["shared_templates"].template_folder)
        == tmp_path / "templates"
    )
    assert Path(app.config["TEMP_DIR"]) == tmp_path / "instance/temp"
    with app.app_context():
        assert "SELECT" in render_template("sparql/stats/descriptor.sparql").upper()


def test_shared_templates_keep_web_templates_available():
    app = Flask("application")
    register_shared_templates(app)
    root = Path(__file__).resolve().parents[3]
    with app.app_context():
        layout = app.jinja_env.get_template("_layout.html")
        assert Path(layout.filename) == root / "src/application/templates/_layout.html"
        query = render_template("sparql/stats/descriptor.sparql")
        assert "SELECT" in query.upper()
        assert "PREFIX" in query.upper()


def test_all_shared_queries_compile(worker_factory):
    app = worker_factory()
    template_root = Path(app.blueprints["shared_templates"].template_folder)
    queries = list((template_root / "sparql").rglob("*.sparql"))
    assert queries
    with app.app_context():
        for path in queries:
            app.jinja_env.get_template(path.relative_to(template_root).as_posix())


def test_missing_configuration_returns_none_without_context(
    worker_factory, monkeypatch
):
    import worker

    monkeypatch.setattr(worker.mtu, "getConfig", lambda *args, **kwargs: None)
    assert worker_factory() is None
    assert not has_app_context()


@pytest.mark.parametrize("method", ["get", "post"])
def test_stats_dispatch(worker_factory, monkeypatch, method):
    calls = []
    monkeypatch.setattr(
        services, "refreshStats", lambda stat, force=False: calls.append((stat, force))
    )
    client = worker_factory(relax=True).test_client()
    assert getattr(client, method)("/refresh_stats/actual?force=1").text == "OK"
    assert calls == [("actual", True)]
    assert getattr(client, method)("/refresh_stats/invalid").text == "ERROR"
    assert len(calls) == 1


def test_export_dispatch(worker_factory, monkeypatch):
    calls = []
    monkeypatch.setattr(services, "exportData", lambda name: calls.append((name, None)))
    monkeypatch.setattr(
        services, "exportLookup", lambda name, params=None: calls.append((name, params))
    )
    client = worker_factory(relax=True).test_client()
    assert client.get("/export_data/training_base").text == "OK"
    assert (
        client.post("/export_data/marc", json={"marc": {"tree_style": "def"}}).text
        == "OK"
    )
    assert client.get("/export_data/js_all").text == "OK"
    assert calls == [
        ("training_base", None),
        ("marc", {"tree_style": "def"}),
        ("js_all", None),
    ]
    assert client.get("/export_data/invalid").text == "ERROR"


def test_worker_generates_stats_at_shared_paths(tmp_path, monkeypatch):
    app = Flask(__name__, instance_path=str(tmp_path))
    (tmp_path / "_data/out").mkdir(parents=True)
    app.config.update(
        TEMP_DIR=str(tmp_path),
        TARGET_YEAR="2026",
        TARGET_LANG="cs",
        REFRESH_AFTER=30,
    )
    monkeypatch.setattr(
        services.sparql,
        "getSparqlData",
        lambda *args, **kwargs: {"results": {"bindings": [{"count": {"value": "7"}}]}},
    )
    with app.app_context():
        services.refreshStats("actual", force=True)
        path = getStatsFpath("actual")
        assert path.name == "2026_actual.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["mesht_pref"] == {"count": 7}
        assert not busy(getLockFpath("stats"))
        assert getTempFpath("lookups").name == "2026_lookups.json"


def test_worker_training_export_keeps_gzip_csv(tmp_path, monkeypatch):
    app = Flask(__name__, instance_path=str(tmp_path))
    (tmp_path / "_data/out").mkdir(parents=True)
    app.config.update(
        TEMP_DIR=str(tmp_path),
        TARGET_YEAR="2026",
        TARGET_LANG="cs",
        CHAR_NORM_MAP=[],
    )
    monkeypatch.setattr(
        services.sparql,
        "getSparqlData",
        lambda *args, **kwargs: "dstatus\ttstatus\tdui\tlabel\ntrue\ttrue\tD000001\tTest\n",
    )
    with app.app_context():
        services.exportData("training_base")
        output = Path(str(getStatsFpath("training_base", ext="csv")) + ".gz")
        assert output.is_file()
        with gzip.open(output, "rt", encoding="utf-8") as stream:
            assert "Test" in stream.read()
        assert not busy(getLockFpath("stats"))


def test_worker_and_shared_modules_do_not_import_application():
    root = Path(__file__).resolve().parents[3] / "src"
    for package in ("worker", "shared"):
        for path in (root / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    assert all(
                        not alias.name.startswith("application") for alias in node.names
                    ), path
                elif isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith("application"), path
