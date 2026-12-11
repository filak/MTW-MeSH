"""Preservation and failure checks for the complete Docker installation."""

import argparse
import configparser
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3
from unittest.mock import MagicMock

import pytest

spec = importlib.util.spec_from_file_location(
    "docker_install", Path(__file__).resolve().parents[3] / "docker/install.py"
)
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(install.tempfile, "gettempdir", lambda: str(tmp_path))


def write_ini(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[appconf]\nTARGET_YEAR=2027\nPREV_YEAR_DEF=2026\nPREV_YEARS=2026\n"
        "CREATED_AFTER=2027-01-01\nREVISED_AFTER=2027-01-01\n"
        "[sparqlconf]\nTARGET_LANG=cs\nTARGET_NS=http://example.test/\n"
        "SOURCE_NS=http://id.nlm.nih.gov/mesh/\n"
        "[flowconf]\nROLES=viewer\nDESC_NOTES=annotation\nTRX_NOTES=annotation\n",
        encoding="utf-8",
    )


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
def test_worker_launcher_keeps_token_authentication_enabled(
    operation, monkeypatch, tmp_path
):
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf/mtw.ini").write_text("[appconf]\n", encoding="utf-8")
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    commands = []
    monkeypatch.setattr(install.sys, "argv", ["install.py", operation])
    monkeypatch.setattr(
        install.os, "execvp", lambda executable, arguments: commands.append(arguments)
    )
    install.main()
    assert ("--relax" in commands[0]) == (operation == "web")
    config = install.load_config(Path(commands[0][3]))
    assert config["worker"]["API_STATUS"] == "private"
    assert not config.getboolean("appconf", "DEV_DISABLE_CSRF")


@pytest.mark.parametrize("operation", ["web", "web-health"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "/mtw"),
        ("custom", "/custom"),
        (" /nested/mesh/ ", "/nested/mesh"),
        ("/", "/"),
        ("", "/"),
    ],
)
@pytest.mark.parametrize("source", ["environment", "cli"])
def test_web_prefix_is_shared_by_launcher_and_health_check(
    operation, value, expected, source, tmp_path, monkeypatch
):
    monkeypatch.delenv("MTW_WEB_PREFIX", raising=False)
    arguments = ["install.py", operation]
    if value is not None:
        if source == "environment":
            monkeypatch.setenv("MTW_WEB_PREFIX", value)
        else:
            monkeypatch.setenv("MTW_WEB_PREFIX", "ignored")
            arguments.extend(["--prefix", value])
    monkeypatch.setattr(install.sys, "argv", arguments)
    monkeypatch.setattr(install, "runtime_config", lambda: tmp_path / "runtime.ini")
    execute = MagicMock()
    monkeypatch.setattr(install.os, "execvp", execute)
    request = MagicMock()
    request.return_value.__enter__.return_value.status = 200
    monkeypatch.setattr(install, "urlopen", request)

    install.main()

    if operation == "web":
        command = execute.call_args.args[1]
        assert command[command.index("--prefix") + 1] == expected
        request.assert_not_called()
    else:
        request.assert_called_once_with(
            f"http://127.0.0.1:5900{expected.rstrip('/')}/assets-mtw/img/favicon.ico",
            timeout=3,
        )
        execute.assert_not_called()


def test_selected_ini_is_preserved_and_reloaded(tmp_path, monkeypatch):
    (tmp_path / "conf").mkdir()
    source = tmp_path / "conf/mtw.ini"
    original = (
        "# Preserve comments\n[appconf]\nTARGET_YEAR=2027\n"
        "DATABASE_TYPE=postgres\nSQLITE_DB=development\nDEV_DISABLE_CSRF=True\n"
        "CUSTOM=100%\nSRC_DIR=F:/input\nEXP_DIR=F:/output\n"
        "[sparqlconf]\nTARGET_LANG=fr\nTARGET_NS=https://example.test/\n"
        "[flowconf]\nROLES=viewer,editor\n"
    )
    source.write_text(original, encoding="utf-8")
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    monkeypatch.setenv("MTW_YEAR", "2026")
    config = install.load_config(install.runtime_config())
    assert source.read_text(encoding="utf-8") == original
    assert config["appconf"]["TARGET_YEAR"] == "2027"
    assert config["appconf"]["CUSTOM"] == "100%"
    assert config["appconf"]["SQLITE_DB"] == "mtw"
    assert config["appconf"]["DATABASE_TYPE"] == "sqlite"
    # Legacy values are preserved in the source but no longer used by the app.
    assert config["appconf"]["EXP_DIR"] == "F:/output"
    assert config["sparqlconf"]["TARGET_LANG"] == "fr"
    assert config["flowconf"]["ROLES"] == "viewer,editor"
    assert config["sparqlconf"]["SPARQL_HOST"] == "http://fuseki:3030/"
    source.write_text(original.replace("2027", "2028"), encoding="utf-8")
    assert (
        install.load_config(install.runtime_config())["appconf"]["TARGET_YEAR"]
        == "2028"
    )


def test_missing_ini_requires_prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    with pytest.raises(ValueError, match="Run prepare first"):
        install.runtime_config()


def test_repository_ini_can_be_used_without_extra_application_settings(
    tmp_path, monkeypatch
):
    source = Path(__file__).resolve().parents[3] / "instance/conf/mtw.ini"
    before = source.read_bytes()
    monkeypatch.setattr(install, "selected_config", lambda: source)
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    install.validate()
    assert source.read_bytes() == before


def test_selected_ini_does_not_allow_replacement_database(tmp_path, monkeypatch):
    write_ini(tmp_path / "conf/mtw.ini")
    (tmp_path / ".docker-database-initialized").touch()
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    monkeypatch.setattr(install, "DEFAULTS", tmp_path / "defaults")
    with pytest.raises(ValueError, match="initialization refused"):
        install.initialize()


@pytest.mark.parametrize("existing_counter", [None, 17])
def test_new_installation_initializes_from_selected_ini(
    tmp_path, monkeypatch, existing_counter
):
    instance, defaults = tmp_path / "instance", tmp_path / "defaults"
    (instance / "conf").mkdir(parents=True)
    (defaults / "conf").mkdir(parents=True)
    source = instance / "conf/mtw.ini"
    write_ini(source)
    original = source.read_text(encoding="utf-8")
    if existing_counter is not None:
        (instance / "conf/pid_counter.json").write_text(
            json.dumps(
                {"cpid_count": existing_counter, "issued": [], "issued_for": []}
            ),
            encoding="utf-8",
        )
    (instance / "conf/mtw-admin.tmp").write_text("existing keys", encoding="utf-8")
    monkeypatch.setattr(install, "INSTANCE", instance)
    monkeypatch.setattr(install, "DEFAULTS", defaults)

    def initialize_database(command, check):
        config = install.load_config(Path(command[-1]))
        assert check is True
        assert config["appconf"]["TARGET_YEAR"] == "2027"
        assert config["appconf"]["SQLITE_DB"] == "mtw"
        raise RuntimeError("initialization reached")

    monkeypatch.setattr(install.subprocess, "run", initialize_database)
    with pytest.raises(RuntimeError, match="initialization reached"):
        install.initialize()
    assert source.read_text(encoding="utf-8") == original
    assert json.loads(
        (instance / "conf/pid_counter.json").read_text(encoding="utf-8")
    ) == {
        "cpid_count": existing_counter or 0,
        "issued": [],
        "issued_for": [],
    }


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


def test_restore_sqlite_command_preserves_data_and_refuses_overwrite(
    tmp_path, monkeypatch
):
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "legacy.bak"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE user (id INTEGER, password TEXT)")
        connection.execute("INSERT INTO user VALUES (17, 'original password hash')")
        connection.execute("CREATE TABLE audit (id INTEGER, snapshot TEXT)")
        connection.execute("INSERT INTO audit VALUES (73, 'original snapshot')")
    before = source.read_bytes()
    monkeypatch.setattr(install, "INSTANCE", instance)
    ownership = MagicMock()
    monkeypatch.setattr(install, "own_files", ownership)
    monkeypatch.setitem(install.sys.modules, "fcntl", MagicMock())
    monkeypatch.setattr(
        install.sys,
        "argv",
        ["install.py", "restore-sqlite", "--database", str(source)],
    )
    monkeypatch.setattr(
        install.subprocess, "run", lambda *a, **k: pytest.fail("No initialization")
    )

    install.main()

    target = instance / "db/mtw.db"
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("SELECT * FROM user").fetchall() == [
            (17, "original password hash")
        ]
        assert connection.execute("SELECT * FROM audit").fetchall() == [
            (73, "original snapshot")
        ]
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall() == [("audit",), ("user",)]
    assert source.read_bytes() == before
    assert not (instance / "conf").exists()
    ownership.assert_called_once_with()
    restored = target.read_bytes()
    with pytest.raises(SystemExit) as error:
        install.main()
    assert error.value.code == 1
    assert target.read_bytes() == restored


@pytest.mark.parametrize("kind", ["missing", "corrupt", "unspecified"])
def test_restore_sqlite_rejects_invalid_input_without_creating_database(
    kind, tmp_path, monkeypatch
):
    instance = tmp_path / "instance"
    source = tmp_path / "legacy.bak"
    if kind == "corrupt":
        source.write_bytes(b"not a SQLite database")
    monkeypatch.setattr(install, "INSTANCE", instance)
    with pytest.raises((ValueError, sqlite3.Error)):
        install.restore_sqlite(None if kind == "unspecified" else source)
    assert not (instance / "db/mtw.db").exists()
    if kind == "missing":
        assert not source.exists()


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
    write_ini(instance / "conf/mtw.ini")
    (instance / "conf/mtw-docker.ini").touch()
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
    path = tmp_path / "conf/mtw.ini"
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


def test_prepare_creates_layout_without_databases_and_preserves_edits(
    tmp_path, monkeypatch
):
    instance, defaults = tmp_path / "instance", tmp_path / "defaults"
    instance.mkdir()
    write_ini(defaults / "conf/mtw.ini")
    monkeypatch.setattr(install, "INSTANCE", instance)
    monkeypatch.setattr(install, "DEFAULTS", defaults)
    monkeypatch.setattr(install, "own_files", lambda: None)
    install.prepare()
    for kind in ("db", "rdf"):
        assert (instance / "_data/imports" / kind).is_dir()
        assert (instance / "_data/backups" / kind).is_dir()
    assert (instance / "_data/backups/sets").is_dir()
    assert not (instance / "db/mtw.db").exists()
    assert not (instance / "conf/mtw-admin.tmp").exists()
    source = instance / "conf/mtw.ini"
    source.write_text("# User edit\n", encoding="utf-8")
    install.prepare()
    assert source.read_text(encoding="utf-8") == "# User edit\n"


def test_prepare_retains_legacy_docker_configuration(tmp_path, monkeypatch):
    write_ini(tmp_path / "conf/mtw-docker.ini")
    before = (tmp_path / "conf/mtw-docker.ini").read_bytes()
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    monkeypatch.setattr(install, "DEFAULTS", tmp_path / "defaults")
    monkeypatch.setattr(install, "own_files", lambda: None)
    install.prepare()
    assert (tmp_path / "conf/mtw.ini").read_bytes() == before


def test_incomplete_ini_rejected_before_database_initialization(tmp_path, monkeypatch):
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf/mtw.ini").write_text("[appconf]\n", encoding="utf-8")
    monkeypatch.setattr(install, "INSTANCE", tmp_path)
    monkeypatch.setattr(
        install.subprocess, "run", lambda *a, **k: pytest.fail("No database writes")
    )
    with pytest.raises(ValueError, match="TARGET_YEAR"):
        install.initialize()


def test_sqlite_backup_reaches_host_mount_and_refuses_overwrite(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    (instance / "db").mkdir(parents=True)
    source = instance / "db/mtw.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE retained (id INTEGER)")
        connection.execute("INSERT INTO retained VALUES (73)")
    directory = tmp_path / "host-backups/db"
    monkeypatch.setattr(install, "INSTANCE", instance)
    real_path = Path
    monkeypatch.setattr(
        install,
        "Path",
        lambda value: directory if value == "/backups/db" else real_path(value),
    )
    install.backup_sqlite("snapshot.bak")
    target = directory / "snapshot.bak"
    with closing(sqlite3.connect(target)) as connection:
        assert connection.execute("SELECT id FROM retained").fetchall() == [(73,)]
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        install.backup_sqlite("snapshot.bak")
    assert target.read_bytes() == before
