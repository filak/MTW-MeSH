"""Preservation and failure checks for the complete Docker installation."""

import argparse
import configparser
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

spec = importlib.util.spec_from_file_location(
    "docker_install", Path(__file__).resolve().parents[3] / "docker/install.py"
)
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def test_docker_config_preserves_translation_contract_and_literal_values():
    config = configparser.ConfigParser(interpolation=None)
    config.read_dict(
        {
            "appconf": {
                "DATABASE_TYPE": "mssql",
                "DATABASE_NAME": "legacy",
                "TARGET_YEAR": "2025",
                "CUSTOM": "100%",
            },
            "sparqlconf": {
                "TARGET_LANG": "fr",
                "TARGET_NS": "https://example.test/translation/",
                "SOURCE_NS": "https://example.test/source/",
            },
        }
    )
    install.docker_config(config)
    assert config["appconf"]["DATABASE_TYPE"] == "sqlite"
    assert "DATABASE_NAME" not in config["appconf"]
    assert config["appconf"]["CUSTOM"] == "100%"
    assert config["appconf"]["TARGET_YEAR"] == "2025"
    assert config["sparqlconf"]["TARGET_LANG"] == "fr"
    assert config["sparqlconf"]["SOURCE_NS"] == "https://example.test/source/"


@pytest.mark.parametrize("operation", ["web", "worker"])
def test_worker_launcher_keeps_token_authentication_enabled(operation, monkeypatch):
    commands = []
    monkeypatch.setattr(install.sys, "argv", ["install.py", operation])
    monkeypatch.setattr(
        install.os, "execvp", lambda executable, arguments: commands.append(arguments)
    )
    install.main()
    assert ("--relax" in commands[0]) == (operation == "web")


def test_sqlite_copy_preserves_identifiers_and_refuses_existing_file(tmp_path):
    source, target = tmp_path / "source.db", tmp_path / "target.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE audit (id INTEGER, snapshot TEXT)")
        connection.execute("INSERT INTO audit VALUES (73, 'keep snapshot')")
    install.sqlite_copy(source, target)
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT * FROM audit").fetchall() == [
            (73, "keep snapshot")
        ]
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        install.sqlite_copy(source, target)
    assert target.read_bytes() == before


def test_missing_sqlite_source_does_not_create_empty_replacement(tmp_path):
    with pytest.raises(sqlite3.Error):
        install.sqlite_copy(tmp_path / "missing.db", tmp_path / "target.db")
    assert not list(tmp_path.iterdir())


def test_copy_new_never_overwrites_private_configuration(tmp_path):
    source, target = tmp_path / "source", tmp_path / "private"
    source.write_text("new", encoding="utf-8")
    target.write_text("retained", encoding="utf-8")
    with pytest.raises(FileExistsError):
        install.copy_new(source, target)
    assert target.read_text(encoding="utf-8") == "retained"


def test_existing_instance_cannot_initialize_replacement_database(
    tmp_path, monkeypatch
):
    instance, defaults = tmp_path / "instance", tmp_path / "defaults"
    (instance / "conf").mkdir(parents=True)
    defaults.mkdir()
    (instance / "conf/mtw-docker.ini").write_text(
        "[appconf]\nDATABASE_TYPE=sqlite\nSQLITE_DB=mtw\n", encoding="utf-8"
    )
    monkeypatch.setattr(install, "INSTANCE", instance)
    monkeypatch.setattr(install, "DEFAULTS", defaults)
    with pytest.raises(ValueError, match="initialization refused"):
        install.initialize()
    assert not (instance / "db/mtw.db").exists()


def test_tampered_bundle_is_rejected_before_restoring_database(tmp_path, monkeypatch):
    instance, bundle = tmp_path / "instance", tmp_path / "bundle"
    instance.mkdir()
    bundle.mkdir()
    (bundle / "management.db").write_bytes(b"tampered")
    (bundle / "manifest.json").write_text(
        json.dumps({"format": 1, "files": {"management.db": "0" * 64}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(install, "INSTANCE", instance)
    with pytest.raises(ValueError, match="checksum"):
        install.restore(argparse.Namespace(bundle=bundle))
    assert not list(instance.iterdir())


def test_annual_config_change_retains_history_and_keys(tmp_path, monkeypatch):
    (tmp_path / "conf").mkdir()
    (tmp_path / "cache").mkdir()
    path = tmp_path / "conf/mtw-docker.ini"
    path.write_text(
        "[appconf]\nTARGET_YEAR=2026\nPREV_YEAR_DEF=2025\nPREV_YEARS=2023,2025\n",
        encoding="utf-8",
    )
    keys = tmp_path / "conf/mtw-admin.tmp"
    keys.write_text("retain keys", encoding="utf-8")
    (tmp_path / "cache/old").touch()
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    monkeypatch.setattr(install, "own_files", lambda: None)
    install.update_year(2027)
    config = install.load_config(path)
    assert config["appconf"]["PREV_YEARS"] == "2023,2025,2026"
    assert config["appconf"]["PREV_YEAR_DEF"] == "2026"
    assert keys.read_text(encoding="utf-8") == "retain keys"
    assert not list((tmp_path / "cache").iterdir())
    install.update_year(2027)
    assert install.load_config(path)["appconf"]["PREV_YEAR_DEF"] == "2026"
