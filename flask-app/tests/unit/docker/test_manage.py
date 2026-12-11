"""Data preservation checks for the container preparation tool."""

import argparse
from contextlib import closing
import importlib.util
from pathlib import Path
import sqlite3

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
