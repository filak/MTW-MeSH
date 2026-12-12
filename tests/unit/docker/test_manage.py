"""Data preservation checks for the container preparation tool."""

import argparse
from contextlib import closing
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

import pytest

MODULE = Path(__file__).resolve().parents[3] / "docker/manage.py"
spec = importlib.util.spec_from_file_location("docker_manage", MODULE)
manage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manage)


@pytest.fixture
def arguments(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(manage, "DATA", data)
    return argparse.Namespace(
        operation="clean",
        mesh=tmp_path / "mesh.nt",
        url=None,
        year=2026,
        source_ns="http://id.nlm.nih.gov/mesh/",
        backup=None,
        translations=None,
        mesh_sha256=None,
        management_db=None,
        management_name="mtw.db",
    )


def test_existing_volume_is_untouched(arguments):
    marker = manage.DATA / "existing"
    marker.write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="not empty"):
        manage.prepare(arguments)
    assert marker.read_text(encoding="utf-8") == "keep"
    assert list(manage.DATA.iterdir()) == [marker]


def test_clean_rejects_translation_inputs(arguments):
    arguments.translations = Path("translation.nt")
    with pytest.raises(ValueError, match="only the English"):
        manage.prepare(arguments)
    assert not list(manage.DATA.iterdir())


@pytest.mark.parametrize("backup,translations", [(None, None), ("backup.nt", "trx.nt")])
def test_update_requires_one_translation_source(arguments, backup, translations):
    arguments.operation = "update"
    arguments.backup = backup
    arguments.translations = translations
    with pytest.raises(ValueError, match="exactly one"):
        manage.prepare(arguments)


def test_checksum_failure_prevents_loading(arguments, monkeypatch):
    arguments.mesh.write_text('<urn:s> <urn:p> "test" .\n', encoding="utf-8")
    arguments.mesh_sha256 = "0" * 64
    monkeypatch.setattr(manage, "run", lambda *args: pytest.fail("Jena must not run"))
    with pytest.raises(ValueError, match="SHA256"):
        manage.prepare(arguments)
    assert not (manage.DATA / "ready.json").exists()
    assert (manage.DATA / "preparing").exists()


def test_indexing_failure_does_not_publish_store(arguments, monkeypatch):
    arguments.mesh.write_text('<urn:s> <urn:p> "test" .\n', encoding="utf-8")

    def jena(*args):
        if "jena.textindexer" in args:
            raise manage.subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(manage, "run", jena)
    with pytest.raises(manage.subprocess.CalledProcessError):
        manage.prepare(arguments)
    assert not (manage.DATA / "ready.json").exists()


def test_sqlite_restore_preserves_rows_and_refuses_overwrite(tmp_path, monkeypatch):
    source = tmp_path / "backup.db"
    destination = tmp_path / "management"
    destination.mkdir()
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE audit (id INTEGER, snapshot TEXT)")
        connection.execute("INSERT INTO audit VALUES (42, 'preserved')")
    # Redirect only the fixed management directory.
    original_path = Path
    monkeypatch.setattr(
        manage,
        "Path",
        lambda value: destination if value == "/management" else original_path(value),
    )
    manage.restore_management(source, "restored.db")
    restored = destination / "restored.db"
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("SELECT * FROM audit").fetchall() == [
            (42, "preserved")
        ]
    before = restored.read_bytes()
    with pytest.raises(FileExistsError):
        manage.restore_management(source, "restored.db")
    assert restored.read_bytes() == before
    assert source.exists()


@pytest.mark.parametrize("name", ["../escape.db", "/absolute.db", "database.txt"])
def test_sqlite_restore_rejects_unsafe_destination(name):
    with pytest.raises(ValueError, match="basename"):
        manage.restore_management(Path("unused.db"), name)


def test_splitter_rejects_nquads(tmp_path):
    with pytest.raises(ValueError, match="Splitting requires"):
        manage.extract_translation(tmp_path / "backup.nq.gz", tmp_path / "trx.nt.gz")


@pytest.mark.parametrize("ui", [False, True])
def test_serve_retains_volume_lock_and_selects_ui(tmp_path, monkeypatch, ui):
    monkeypatch.setattr(manage, "DATA", tmp_path)
    (tmp_path / "ready.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FUSEKI_BASE", "/data/fuseki")
    monkeypatch.setattr(sys, "argv", ["manage.py", "serve"] + (["--ui"] if ui else []))
    locked = []
    monkeypatch.setitem(
        sys.modules,
        "fcntl",
        SimpleNamespace(
            LOCK_EX=2, LOCK_NB=4, flock=lambda fd, flags: locked.append(fd)
        ),
    )

    class ServerStarted(Exception):
        pass

    def execute(program, command):
        assert program == "java"
        assert len(locked) == 1
        assert manage.os.get_inheritable(locked[0])
        expected = "FusekiServerCmd" if ui else "FusekiMainCmd"
        assert command[3] == f"org.apache.jena.fuseki.main.cmds.{expected}"
        assert f"--conf={manage.CONFIG}" in command
        assert "--port=3030" in command
        assert "--ping" in command
        raise ServerStarted

    monkeypatch.setattr(manage.os, "execvp", execute)
    with pytest.raises(ServerStarted):
        manage.main()
    if ui:
        base = tmp_path / "fuseki-dev"
        assert manage.os.environ["FUSEKI_BASE"] == str(base)
        assert (base / "shiro.ini").read_text(
            encoding="utf-8"
        ) == "[urls]\n/** = anon\n"
    else:
        assert manage.os.environ["FUSEKI_BASE"] == "/data/fuseki"
        assert not (tmp_path / "fuseki-dev").exists()


def test_ui_rejects_preparation_before_creating_files(tmp_path, monkeypatch):
    monkeypatch.setattr(manage, "DATA", tmp_path)
    monkeypatch.setattr(sys, "argv", ["manage.py", "clean", "--ui"])
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert error.value.code == 2
    assert not list(tmp_path.iterdir())


def test_installation_rdf_settings_come_from_host_ini(arguments, tmp_path, monkeypatch):
    ini = tmp_path / "mtw.ini"
    ini.write_text(
        "[appconf]\nTARGET_YEAR=2027\n[sparqlconf]\nSOURCE_NS=https://example.test/mesh/\n"
        "[docker]\nMESH_FILE=/input/rdf/local.nt\nMESH_SHA256=abc\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MTW_INSTALL_CONFIG", str(ini))
    monkeypatch.setenv("MTW_YEAR", "2026")
    captured = []
    monkeypatch.setattr(manage, "prepare", lambda args: captured.append(args))
    monkeypatch.setattr(manage, "set_owner", lambda path: None)
    manage.ensure(arguments)
    assert captured[0].year == 2027
    assert captured[0].source_ns == "https://example.test/mesh/"
    assert captured[0].mesh == Path("/input/rdf/local.nt")
    assert captured[0].url is None
    assert captured[0].mesh_sha256 == "abc"


def test_existing_rdf_must_match_ini_without_running_jena(
    arguments, tmp_path, monkeypatch
):
    ini = tmp_path / "mtw.ini"
    ini.write_text(
        "[appconf]\nTARGET_YEAR=2027\n[sparqlconf]\nSOURCE_NS=http://example.test/\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MTW_INSTALL_CONFIG", str(ini))
    ready = manage.DATA / "ready.json"
    ready.write_text(
        json.dumps({"year": 2026, "source_ns": "http://example.test/"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(manage, "prepare", lambda args: pytest.fail("No RDF writes"))
    with pytest.raises(ValueError, match="does not match"):
        manage.ensure(arguments)
    ready.write_text(
        json.dumps({"year": 2027, "source_ns": "http://example.test/"}),
        encoding="utf-8",
    )
    manage.ensure(arguments)


def test_dump_refuses_existing_file_and_removes_failed_output(tmp_path, monkeypatch):
    target = tmp_path / "snapshot.nq.gz"
    target.write_bytes(b"retained")
    with pytest.raises(FileExistsError):
        manage.dump_gzip(["unused"], target)
    assert target.read_bytes() == b"retained"
    target.unlink()

    class FailedDump:
        stdout = io.BytesIO(b"partial RDF")
        returncode = 1

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def wait(self):
            return 1

    monkeypatch.setattr(manage.subprocess, "Popen", lambda *a, **k: FailedDump())
    with pytest.raises(manage.subprocess.CalledProcessError):
        manage.dump_gzip(["jena"], target)
    assert not target.exists()
