"""Data preservation checks for the container preparation tool."""

import argparse
import gzip
import io
import json
import os
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import sys

import pytest

from mtw.cli import parser
from mtw.config import rdf_arguments, resolve
from mtw.rdf import RdfManager
from mtw import rdf
from application.modules.database_migrations import latest_revision
import subprocess

pytestmark = pytest.mark.usefixtures("fake_rdf_riot")


@pytest.fixture
def turtle_jena(fake_rdf_riot):
    return fake_rdf_riot


@pytest.mark.parametrize("suffix", [".ttl", ".ttl.gz", ".nq", ".nq.gz"])
@pytest.mark.parametrize("operation", ["clean", "ensure", "update", "restore"])
def test_turtle_preparation(
    arguments, monkeypatch, turtle_jena, suffix, operation, caplog
):
    from rdflib import Graph, Literal, URIRef

    caplog.set_level("INFO", logger="mtw")

    source = arguments.mesh.with_name("mesh" + suffix)
    content = (
        "@prefix m: <http://id.nlm.nih.gov/mesh/2027/> .\n"
        '@prefix p: <http://example.org/> .\nm:D1 p:label """English\nlabel"""@en ; '
        "p:related m:D2 .\n"
    )
    if suffix.startswith(".nq"):
        content = (
            '<http://id.nlm.nih.gov/mesh/2027/D1> <http://example.org/label> "English\\nlabel"@en <http://example.org/graph> .\n'
            "<http://id.nlm.nih.gov/mesh/2027/D1> <http://example.org/related> <http://id.nlm.nih.gov/mesh/2027/D2> <http://example.org/graph> .\n"
        )
    opener = gzip.open if suffix.endswith(".gz") else open
    with opener(source, "wt", encoding="utf-8", newline="\n") as output:
        output.write(content)
    original = source.read_bytes()
    arguments.mesh = source
    arguments.operation = operation
    if operation == "restore":
        arguments.mesh = None
        arguments.backup = source
    if operation == "update":
        arguments.translations = source.with_name("translation" + suffix)
        with opener(arguments.translations, "wt", encoding="utf-8") as output:
            output.write(
                '<urn:s> <urn:p> "Překlad"@cs'
                + (" <urn:graph>" if suffix.startswith(".nq") else "")
                + " ."
            )
    temporary_inputs = []

    def run(*command):
        if command[0] != "tdb2.tdbloader":
            return
        loaded = Path(command[2])
        assert loaded != source
        temporary_inputs.append(loaded)
        with (
            gzip.open(loaded, "rb") if loaded.suffix == ".gz" else loaded.open("rb")
        ) as stream:
            graph = Graph().parse(stream, format="nt")
        namespace = "http://id.nlm.nih.gov/mesh/" + (
            "2027/" if operation == "restore" else ""
        )
        assert (
            URIRef(namespace + "D1"),
            URIRef("http://example.org/label"),
            Literal("English\nlabel", lang="en"),
        ) in graph
        assert (
            URIRef(namespace + "D1"),
            URIRef("http://example.org/related"),
            URIRef(namespace + "D2"),
        ) in graph
        if operation == "update":
            assert command[3] != str(arguments.translations)
            temporary_inputs.append(Path(command[3]))
            with gzip.open(command[3], "rb") as stream:
                assert (
                    Literal("Překlad", lang="cs")
                    in Graph().parse(stream, format="nt").objects()
                )

    monkeypatch.setattr(manage, "run", run)

    # The update report uses a separate query child, not the conversion child.
    @contextmanager
    def query(command, **kwargs):
        if command[0] == "riot":
            with RdfManager._child(manage, command, **kwargs) as process:
                yield process
            return

        class Process:
            def wait(self):
                return 0

        kwargs["stdout"].write("?resource\n")
        yield Process()

    monkeypatch.setattr(manage, "_child", query)
    monkeypatch.setattr(manage, "set_owner", lambda root: None)
    if operation == "ensure":
        manage.ensure(arguments)
    else:
        manage.prepare(arguments)
    assert len(
        [call for call in turtle_jena if "--output=NT" in call or "--output=NQ" in call]
    ) == (2 if operation == "update" else 1)
    assert source.read_bytes() == original
    assert all(not path.exists() for path in temporary_inputs)
    metadata = json.loads((manage.DATA / "ready.json").read_text())
    assert metadata["inputs"][0] == {
        "name": source.name,
        "sha256": manage.fingerprint(source),
    }
    assert "Computing RDF checksum" in caplog.text
    assert "Converting RDF" in caplog.text
    assert "Loading RDF into triplestore" in caplog.text
    assert "Building RDF text index" in caplog.text
    assert "completed" in caplog.text


@pytest.mark.parametrize("suffix", [".ttl", ".ttl.gz", ".nt", ".nt.gz"])
@pytest.mark.parametrize("has_translation", [True, False])
def test_graph_backup_extraction(tmp_path, turtle_jena, suffix, has_translation):
    from rdflib import Graph, Literal

    source = tmp_path / ("backup" + suffix)
    target = tmp_path / "translation.nt.gz"
    content = '<urn:s> <urn:english> "Old English" .\n'
    if has_translation:
        content += (
            '<urn:s> <http://www.medvik.cz/schema/mesh/vocab/#label> "Překlad"@cs .\n'
        )
    if suffix.startswith(".ttl"):
        content = (
            "@prefix t: <http://www.medvik.cz/schema/mesh/vocab/#> .\n"
            + content.replace(
                "<http://www.medvik.cz/schema/mesh/vocab/#label>", "t:label"
            )
        )
    opener = gzip.open if suffix.endswith(".gz") else open
    with opener(source, "wt", encoding="utf-8") as output:
        output.write(content)
    original = source.read_bytes()
    if has_translation:
        manage.extract_translation(source, target)
        with gzip.open(target, "rb") as stream:
            graph = Graph().parse(stream, format="nt")
        assert len(graph) == 1
        assert list(graph.objects()) == [Literal("Překlad", lang="cs")]
        with pytest.raises(FileExistsError):
            manage.extract_translation(source, target)
    else:
        with pytest.raises(ValueError, match="no translation predicates"):
            manage.extract_translation(source, target)
        assert not target.exists()
    assert source.read_bytes() == original


@pytest.mark.parametrize("interrupt", [False, True])
def test_failed_turtle_conversion_removes_partial_output(
    tmp_path, monkeypatch, interrupt
):
    target = tmp_path / "converted.nt.gz"

    @contextmanager
    def child(*args, **kwargs):
        class Process:
            stdout = io.BytesIO(b'<urn:s> <urn:p> "partial" .\n')
            returncode = 1

            def wait(self):
                if interrupt:
                    raise KeyboardInterrupt
                return 1

        yield Process()

    monkeypatch.setattr(manage, "_child", child)
    with pytest.raises(
        KeyboardInterrupt if interrupt else subprocess.CalledProcessError
    ):
        manage.turtle_to_ntriples(tmp_path / "invalid.ttl", target)
    assert not target.exists()


@pytest.mark.parametrize("ui", [False, True])
@pytest.mark.parametrize("configured", [False, True])
def test_serve_uses_fuseki_base_without_changing_parent_environment(
    tmp_path, monkeypatch, ui, configured
):
    manage.DATA.mkdir(parents=True)
    (manage.DATA / "Data-0001").mkdir()
    manage.index_dir.mkdir(parents=True)
    (manage.index_dir / "segments_1").touch()
    (manage.DATA / "ready.json").write_text("{}", encoding="utf-8")
    base = tmp_path / "service-runtime"
    base.mkdir()
    security = base / "shiro.ini"
    security.write_text("private service security", encoding="utf-8")
    manage.settings.fuseki_base = base if configured else None
    monkeypatch.setenv("FUSEKI_BASE", "parent-environment")
    monkeypatch.setattr(manage, "write_assembler", lambda **kwargs: None)
    calls = []

    def run(*command, env=None):
        calls.append((command, env))

    monkeypatch.setattr(manage, "run", run)
    manage.serve(ui=ui)
    command, environment = calls[0]
    if ui:
        expected = base / "mtw-dev" if configured else manage.DATA / "fuseki-dev"
        assert environment["FUSEKI_BASE"] == str(expected)
        assert (expected / "shiro.ini").read_text() == "[urls]\n/** = anon\n"
        assert "FusekiServerCmd" in " ".join(command)
    else:
        assert environment["FUSEKI_BASE"] == (
            str(base) if configured else "parent-environment"
        )
        assert "FusekiMainCmd" in " ".join(command)
    assert os.environ["FUSEKI_BASE"] == "parent-environment"
    assert security.read_text() == "private service security"


@pytest.fixture(autouse=True)
def manager(tmp_path, monkeypatch):
    global manage
    from shared.term_lookup import TermLookup

    monkeypatch.setattr(
        RdfManager,
        "translation_lookup",
        lambda self: TermLookup(
            self.settings.instance_dir,
            {"TARGET_LANG": "cs", "TARGET_NS": "http://example.test/mesh/"},
        ),
    )
    monkeypatch.setattr(RdfManager, "rebuild_term_lookup", lambda *args, **kwargs: None)
    monkeypatch.delenv("FUSEKI_BASE", raising=False)
    monkeypatch.chdir(tmp_path)
    assembler = tmp_path / "conf/mesh.ttl"
    assembler.parent.mkdir(parents=True)
    from mtw.config import defaults_directory

    assembler.write_bytes((defaults_directory() / "conf/mesh.ttl").read_bytes())
    common, command = parser()
    options, rest = common.parse_known_args(
        ["--instance-dir", str(tmp_path), "rdf", "clean"]
    )
    settings = resolve(command.parse_args(rest, namespace=options))
    manage = RdfManager(settings)


@pytest.fixture
def arguments(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(manage, "DATA", data)
    return argparse.Namespace(
        operation="clean",
        mesh=tmp_path / "mesh.nt",
        year=2026,
        source_ns="http://id.nlm.nih.gov/mesh/",
        backup=None,
        translations=None,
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


@pytest.mark.parametrize("storage", ["triplestore", "index"])
def test_update_requires_operator_to_clear_storage(arguments, storage):
    arguments.operation = "update"
    root = manage.DATA if storage == "triplestore" else manage.index_dir
    root.mkdir(parents=True, exist_ok=True)
    marker = root / "existing"
    marker.write_bytes(b"retained")
    with pytest.raises(ValueError, match="Keep SPARQL_DATASET.*unchanged") as error:
        manage.prepare(arguments)
    assert "set MTW_DATA_VOLUME to an unused volume name and retry" in str(error.value)
    assert "Retain the previous volume for recovery" in str(error.value)
    assert "For native installations" in str(error.value)
    assert marker.read_bytes() == b"retained"
    assert not (manage.DATA / "preparing").exists()


def test_missing_input_failure_suggests_retry(arguments, monkeypatch):
    lock = manage.DATA / ".operation.lock"
    lock.touch()
    monkeypatch.setattr(manage, "run", lambda *args: pytest.fail("Jena must not run"))
    with pytest.raises(ValueError, match="RDF input is missing or empty"):
        manage.prepare(arguments)
    preparing = manage.DATA / "preparing"
    assert preparing.exists()
    with pytest.raises(ValueError, match="--retry"):
        manage.prepare(arguments)
    assert set(manage.DATA.iterdir()) == {lock, preparing}


@pytest.mark.parametrize("failure", ["riot", "tdb2.tdbloader", "java"])
def test_retry_retains_failed_files_and_prepares_same_storage(
    arguments, monkeypatch, failure
):
    failed_at = failure
    arguments.mesh.write_text('<urn:s> <urn:p> "English" .\n', encoding="utf-8")
    lock = manage.DATA / ".operation.lock"
    lock.write_bytes(b"persistent lock")
    lock_inode = lock.stat().st_ino

    def run(*command):
        if command[0] == "tdb2.tdbloader":
            generation = manage.DATA / "Data-0001"
            generation.mkdir()
            (generation / "data").write_bytes(b"partial store")
        if command[0] == "java":
            manage.index_dir.mkdir(parents=True, exist_ok=True)
            (manage.index_dir / "segments_1").write_bytes(b"partial index")
        if command[0] == failure:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(manage, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        manage.prepare(arguments)
    assert (manage.DATA / "preparing").exists()
    arguments.retry = True
    failure = None
    manage.prepare(arguments)
    assert (manage.DATA / "ready.json").is_file()
    assert not (manage.DATA / "preparing").exists()
    retained = list(manage.DATA.parent.glob(manage.DATA.name + ".failed-*"))
    assert len(retained) == 1
    assert (retained[0] / "preparing").exists()
    if failed_at != "riot":
        assert (retained[0] / "Data-0001/data").read_bytes() == b"partial store"
    retained_indexes = list(
        manage.index_dir.parent.glob(manage.index_dir.name + ".failed-*")
    )
    if failed_at == "java":
        assert len(retained_indexes) == 1
        assert (retained_indexes[0] / "segments_1").read_bytes() == b"partial index"
    else:
        assert not retained_indexes
    assert lock.read_bytes() == b"persistent lock"
    assert lock.stat().st_ino == lock_inode


@pytest.mark.parametrize("completed", [False, True])
def test_retry_refuses_unmarked_or_completed_storage(arguments, completed):
    arguments.retry = True
    retained = manage.DATA / "existing"
    retained.write_bytes(b"keep")
    if completed:
        (manage.DATA / "ready.json").write_text("{}", encoding="utf-8")
        (manage.DATA / "preparing").touch()
    before = {path.name: path.read_bytes() for path in manage.DATA.iterdir()}
    with pytest.raises(ValueError, match="--retry requires.*incomplete"):
        manage.prepare(arguments)
    assert {path.name: path.read_bytes() for path in manage.DATA.iterdir()} == before
    assert not list(manage.DATA.parent.glob(manage.DATA.name + ".failed-*"))


def test_failed_retention_can_be_retried_without_losing_files(arguments, monkeypatch):
    arguments.retry = True
    marker = manage.DATA / "preparing"
    marker.touch()
    (manage.DATA / "partial").write_bytes(b"store")
    manage.index_dir.mkdir(parents=True)
    index = manage.index_dir / "partial"
    index.write_bytes(b"index")
    rename = Path.rename

    def fail_index_move(path, target):
        if path == index:
            raise OSError("move failed")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_index_move)
    with pytest.raises(OSError, match="move failed"):
        manage.prepare(arguments)
    assert marker.exists()
    assert index.read_bytes() == b"index"
    monkeypatch.setattr(Path, "rename", rename)
    manage._retain_failed_preparation()
    assert not marker.exists()
    retained_data = list(
        manage.DATA.parent.glob(manage.DATA.name + ".failed-*/partial")
    )
    assert [path.read_bytes() for path in retained_data] == [b"store"]
    retained_index = list(
        manage.index_dir.parent.glob(manage.index_dir.name + ".failed-*/partial")
    )
    assert [path.read_bytes() for path in retained_index] == [b"index"]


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


def test_update_report_requires_backup(arguments):
    arguments.operation = "update"
    arguments.translations = Path("translation.nt")
    arguments.deleted = Path("deleted_mh.txt")
    with pytest.raises(ValueError, match="--deleted requires update with --backup"):
        manage.prepare(arguments)
    assert not (manage.DATA / "preparing").exists()


@pytest.mark.parametrize("suffix", [".nt", ".nt.gz", ".ttl", ".ttl.gz"])
def test_update_loads_separate_inactive_input(arguments, monkeypatch, suffix):
    from rdflib import Graph, Literal, URIRef

    arguments.operation = "update"
    arguments.mesh.write_text('<urn:current> <urn:label> "English" .\n')
    arguments.translations = arguments.mesh.with_name("translation.nt")
    arguments.translations.write_text('<urn:translated> <urn:label> "Translation" .\n')
    arguments.inactive = arguments.mesh.with_name("inactive" + suffix)
    content = (
        "<http://id.nlm.nih.gov/mesh/2027/D1> "
        "<http://id.nlm.nih.gov/mesh/vocab#active> "
        '"false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
    )
    opener = gzip.open if suffix.endswith(".gz") else open
    with opener(arguments.inactive, "wt", encoding="utf-8") as stream:
        stream.write(content)
    original = arguments.inactive.read_bytes()
    loaded = Graph()
    loader_inputs = []

    def run(*command):
        if command[0] == "tdb2.tdbloader":
            for filename in command[2:]:
                path = Path(filename)
                loader_inputs.append(path)
                opener = gzip.open if path.suffix == ".gz" else open
                with opener(path, "rb") as stream:
                    loaded.parse(stream, format="nt")

    @contextmanager
    def query(command, **kwargs):
        if command[0] == "riot":
            with RdfManager._child(manage, command, **kwargs) as process:
                yield process
            return

        class Process:
            def wait(self):
                return 0

        kwargs["stdout"].write("?resource\n")
        yield Process()

    monkeypatch.setattr(manage, "run", run)
    monkeypatch.setattr(manage, "_child", query)
    manage.prepare(arguments)
    assert len(loader_inputs) == 3
    assert len(loaded) == 3
    assert (
        URIRef("http://id.nlm.nih.gov/mesh/D1"),
        URIRef("http://id.nlm.nih.gov/mesh/vocab#active"),
        Literal(False),
    ) in loaded
    assert arguments.inactive.read_bytes() == original
    metadata = json.loads((manage.DATA / "ready.json").read_text())
    assert metadata["inputs"][2] == {
        "name": arguments.inactive.name,
        "sha256": manage.fingerprint(arguments.inactive),
    }
    assert not loader_inputs[2].exists()


@pytest.mark.parametrize(
    "operation,backup", [("clean", False), ("restore", True), ("update", True)]
)
def test_inactive_requires_update_with_translations(arguments, operation, backup):
    arguments.operation = operation
    arguments.inactive = Path("inactive.nt")
    arguments.backup = Path("backup.nq.gz") if backup else None
    arguments.translations = Path("translation.nt")
    with pytest.raises(
        ValueError, match="--inactive requires update with --translations"
    ):
        manage.prepare(arguments)
    assert not (manage.DATA / "preparing").exists()


@pytest.mark.parametrize("content", [None, "", "invalid RDF"])
def test_bad_inactive_prevents_loading(arguments, monkeypatch, content):
    arguments.operation = "update"
    arguments.mesh.write_text('<urn:s> <urn:p> "English" .\n')
    arguments.translations = arguments.mesh
    arguments.inactive = arguments.mesh.with_name("inactive.nt")
    if content is not None:
        arguments.inactive.write_text(content)
    loaded = []
    monkeypatch.setattr(manage, "run", lambda *command: loaded.append(command))
    # Validate through RIOT even when the loader is mocked.
    original_run = manage.run

    def run(*command):
        if command[0] == "riot":
            return RdfManager.run(manage, *command)
        return original_run(*command)

    monkeypatch.setattr(manage, "run", run)
    with pytest.raises(ValueError, match="missing or empty|Invalid RDF"):
        manage.prepare(arguments)
    assert not any(command[0] == "tdb2.tdbloader" for command in loaded)
    assert not (manage.DATA / "ready.json").exists()


@pytest.mark.parametrize("missing", [False, True])
def test_update_rejects_bad_report_before_preparation(arguments, missing):
    arguments.operation = "update"
    arguments.backup = Path("backup.nq.gz")
    arguments.deleted = arguments.mesh.with_name("deleted_mh.txt")
    if not missing:
        arguments.deleted.write_text("Language\tDescriptorUI\nENG\tD1\n")
    with pytest.raises(FileNotFoundError if missing else ValueError):
        manage.prepare(arguments)
    assert not (manage.DATA / "preparing").exists()


@pytest.mark.parametrize("report", [False, True])
@pytest.mark.parametrize(
    "suffix", [".nt", ".nt.gz", ".ttl", ".ttl.gz", ".nq", ".nq.gz"]
)
def test_update_complete_source_preserves_backup_inactive(
    arguments, monkeypatch, suffix, report
):
    from rdflib import Graph, Literal, URIRef

    base = "http://id.nlm.nih.gov/mesh/"
    vocab = base + "vocab#"
    arguments.operation = "update"
    arguments.mesh = arguments.mesh.with_name("mesh_complete.ttl.gz")
    with gzip.open(arguments.mesh, "wt", encoding="utf-8") as stream:
        stream.write(
            f"<{base}D1> <{vocab}active> false .\n"
            f'<{base}D1> <{vocab}prefLabel> "Current inactive label"@en .\n'
            f"<{base}D3> <{vocab}active> true .\n"
        )
    statements = [
        f'<{base}D1> <{vocab}active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        f'<{base}D1> <{vocab}prefLabel> "Old inactive label"@en',
        f'<{base}D2> <{vocab}active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        f"<{base}D2> <{vocab}concept> <{base}M2>",
        f"<{base}M2> <{vocab}term> <{base}T2>",
        f'<{base}T2> <{vocab}prefLabel> "Preserved term"@en',
        f'<{base}D4> <{vocab}active> "true"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        f'<{base}D4> <{vocab}prefLabel> "Newly deleted"@en',
        f'<{base}D2> <http://www.medvik.cz/schema/mesh/vocab/#label> "Překlad"@cs',
    ]
    arguments.backup = arguments.mesh.with_name("backup" + suffix)
    opener = gzip.open if suffix.endswith(".gz") else open
    with opener(arguments.backup, "wt", encoding="utf-8") as stream:
        stream.write(
            "\n".join(
                statement
                + (" <urn:old-graph>" if suffix.startswith(".nq") else "")
                + " ."
                for statement in statements
            )
        )
    if report:
        arguments.deleted = arguments.mesh.with_name("deleted_mh.txt")
        arguments.deleted.write_text(
            "Language\tDescriptorUI\tConceptUI\tString\nENG\tD4\t\tNewly deleted\n"
        )
    original = arguments.backup.read_bytes()
    loaded = Graph()
    loader_inputs = []

    def run(*command):
        if command[0] == "tdb2.tdbloader":
            for filename in command[2:]:
                path = Path(filename)
                loader_inputs.append(path)
                opener = gzip.open if path.suffix == ".gz" else open
                with opener(path, "rb") as stream:
                    loaded.parse(stream, format="nt")

    @contextmanager
    def query(command, **kwargs):
        if command[0] == "riot":
            with RdfManager._child(manage, command, **kwargs) as process:
                yield process
            return

        class Process:
            def wait(self):
                return 0

        kwargs["stdout"].write("?resource\n")
        yield Process()

    monkeypatch.setattr(manage, "run", run)
    monkeypatch.setattr(manage, "_child", query)
    manage.prepare(arguments)
    assert (URIRef(base + "D2"), URIRef(vocab + "active"), Literal(False)) in loaded
    assert Literal("Preserved term", lang="en") in loaded.objects()
    assert Literal("Překlad", lang="cs") in loaded.objects()
    assert Literal("Current inactive label", lang="en") in loaded.objects()
    assert Literal("Old inactive label", lang="en") not in loaded.objects()
    deleted_values = list(loaded.objects(URIRef(base + "D4"), URIRef(vocab + "active")))
    assert deleted_values == ([Literal(False)] if report else [])
    assert (
        Literal("[OBSOLETE] Newly deleted", lang="en") in loaded.objects()
    ) == report
    assert arguments.backup.read_bytes() == original
    assert all(not path.exists() for path in loader_inputs)
    metadata = json.loads((manage.DATA / "ready.json").read_text())
    assert metadata["inactive_backup"]["inactive_subjects"] == 2
    assert metadata["inactive_backup"]["report_subjects"] == int(report)
    assert [entry["name"] for entry in metadata["inputs"]] == [
        arguments.mesh.name,
        arguments.backup.name,
    ] + (["deleted_mh.txt"] if report else [])


def test_missing_local_mesh_prevents_loading(arguments, monkeypatch):
    arguments.mesh = None
    monkeypatch.setattr(manage, "run", lambda *args: pytest.fail("Jena must not run"))
    with pytest.raises(ValueError, match="local MeSH file"):
        manage.prepare(arguments)
    assert not (manage.DATA / "preparing").exists()


def test_indexing_failure_does_not_publish_store(arguments, monkeypatch):
    arguments.mesh.write_text('<urn:s> <urn:p> "test" .\n', encoding="utf-8")

    def jena(*args):
        if "jena.textindexer" in args:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(manage, "run", jena)
    with pytest.raises(subprocess.CalledProcessError):
        manage.prepare(arguments)
    assert not (manage.DATA / "ready.json").exists()


def test_sqlite_restore_preserves_rows_and_refuses_overwrite(tmp_path, monkeypatch):
    source = tmp_path / "backup.db"
    destination = tmp_path / "management"
    destination.mkdir()
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE audit (id INTEGER, snapshot TEXT)")
        connection.execute("INSERT INTO audit VALUES (42, 'preserved')")
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute(
            "INSERT INTO alembic_version VALUES (?)", (latest_revision(),)
        )
    manage.settings.management_dir = destination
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


def test_legacy_management_restore_fails_before_rdf_preparation(arguments, monkeypatch):
    source = arguments.mesh.parent / "legacy.bak"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE audit (id INTEGER)")
    arguments.operation = "restore"
    arguments.mesh = None
    arguments.backup = source.parent / "mesh.nq.gz"
    arguments.management_db = source
    monkeypatch.setattr(manage, "run", lambda *args: pytest.fail("Jena must not run"))
    before = source.read_bytes()
    with pytest.raises(ValueError, match="Unsupported database version for restore"):
        manage.prepare(arguments)
    assert list(manage.DATA.iterdir()) == []
    assert source.read_bytes() == before


@pytest.mark.parametrize("euid", [0, 1234])
@pytest.mark.parametrize("configured", [False, True])
def test_sqlite_restore_ownership(tmp_path, monkeypatch, euid, configured):
    source = tmp_path / "backup.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE audit (id INTEGER)")
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute(
            "INSERT INTO alembic_version VALUES (?)", (latest_revision(),)
        )
    destination = tmp_path / "management"
    destination.mkdir()
    manage.settings.management_dir = destination
    for name, value in (("MTW_UID", "1234"), ("MTW_GID", "2345")):
        if configured:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)
    calls = []
    monkeypatch.setattr(os, "geteuid", lambda: euid, raising=False)
    monkeypatch.setattr(os, "chown", lambda *args: calls.append(args), raising=False)
    manage.restore_management(source, "restored.db")
    restored = destination / "restored.db"
    assert restored.is_file()
    if euid == 0:
        assert calls == [
            (restored, 1234, 2345) if configured else (restored, 1000, 1000)
        ]
    else:
        assert calls == []


@pytest.mark.parametrize("suffix", [".nq", ".nq.gz"])
def test_extract_fuseki_backup_flattens_all_translation_graphs(tmp_path, suffix):
    source = tmp_path / ("backup" + suffix)
    target = tmp_path / "translation.nt.gz"
    data = (
        '<urn:mesh> <urn:english> "Old English" .\n'
        '<urn:mesh> <http://www.medvik.cz/schema/mesh/vocab/#label> "Překlad"@cs .\n'
        '<urn:mesh> <http://www.medvik.cz/schema/mesh/vocab/#note> "line\\nbreak" .\n'
        '<urn:mesh> <http://www.medvik.cz/schema/mesh/vocab/#label> "Named" <urn:other> .\n'
        '<urn:mesh> <urn:note> "http://www.medvik.cz/schema/mesh/vocab/#label" .\n'
        '_:custom <http://www.medvik.cz/schema/mesh/vocab/#label> "Custom" .\n'
    )
    opener = gzip.open if suffix.endswith(".gz") else open
    with opener(source, "wt", encoding="utf-8") as output:
        output.write(data)
    manage.extract_translation(source, target)
    from rdflib import Graph, Literal, URIRef

    with gzip.open(target, "rt", encoding="utf-8") as stream:
        triples = Graph().parse(data=stream.read(), format="nt")
    assert len(triples) == 4
    assert Literal("Named") in set(triples.objects())
    assert (
        URIRef("urn:mesh"),
        URIRef("http://www.medvik.cz/schema/mesh/vocab/#label"),
        Literal("Překlad", lang="cs"),
    ) in triples
    assert Literal("line\nbreak") in set(triples.objects())
    assert source.exists()


@pytest.mark.parametrize(
    "data",
    [
        '<urn:s> <urn:p> "English" .\n',
        '<urn:s> <http://www.medvik.cz/schema/mesh/vocab/#label> "Valid" .\ninvalid\n',
    ],
)
def test_unusable_nquads_leaves_no_translation_export(tmp_path, data):
    source = tmp_path / "backup.nq"
    source.write_text(data, encoding="utf-8")
    target = tmp_path / "translation.nt.gz"
    with pytest.raises(ValueError):
        manage.extract_translation(source, target)
    assert not target.exists()
    assert source.read_text(encoding="utf-8") == data


def test_nquads_extraction_refuses_to_replace_export(tmp_path):
    target = tmp_path / "translation.nt.gz"
    target.write_bytes(b"retained")
    with pytest.raises(FileExistsError):
        manage.extract_translation(tmp_path / "backup.nq", target)
    assert target.read_bytes() == b"retained"


def native_settings(tmp_path, *extra):
    assembler = tmp_path / "instance/conf/mesh.ttl"
    assembler.parent.mkdir(parents=True, exist_ok=True)
    assembler.write_text(
        "@prefix tdb2: <http://jena.apache.org/2016/tdb#> .\n"
        "@prefix text: <http://jena.apache.org/text#> .\n"
        '<urn:store> tdb2:location "databases/mesh2027" .\n'
        '<urn:index> text:directory "indexes/mesh2027" .\n'
        '<urn:service> <http://jena.apache.org/fuseki#name> "mesh2027" .\n',
        encoding="utf-8",
    )
    common, command = parser()
    options, rest = common.parse_known_args(
        [
            "--instance-dir",
            str(tmp_path / "instance"),
            "rdf",
            "update",
            *extra,
        ]
    )
    args = command.parse_args(rest, namespace=options)
    args.set_values.append("sparqlconf.SPARQL_DATASET=mesh2027")
    return resolve(args)


def test_native_paths_are_relative_to_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = native_settings(tmp_path)
    assert settings.data_dir == tmp_path / "databases/mesh2027"
    assert settings.index_dir == tmp_path / "indexes/mesh2027"
    manager = RdfManager(settings)
    assert manager.database_dir == settings.data_dir
    assert manager.index_dir == settings.index_dir
    original = settings.assembler.read_bytes()
    assert manager.CONFIG == settings.assembler
    assert settings.assembler.read_bytes() == original


@pytest.mark.parametrize("source", ["cli", "environment", "ini", "override"])
def test_native_paths_use_selected_fuseki_base(tmp_path, monkeypatch, source):
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    base = tmp_path / "runtime"
    config = tmp_path / "mtw.ini"
    config.write_text("[management]\nFUSEKI_BASE=runtime\n", encoding="utf-8")
    extra = []
    monkeypatch.delenv("FUSEKI_BASE", raising=False)
    if source == "cli":
        extra = ["--fuseki-base", str(base)]
    elif source == "environment":
        monkeypatch.setenv("FUSEKI_BASE", str(base))
    elif source == "ini":
        extra = ["--config", str(config)]
    else:
        monkeypatch.setenv("FUSEKI_BASE", str(tmp_path / "ignored"))
        extra = ["--config", str(config), "--set", "management.FUSEKI_BASE=runtime"]
    settings = native_settings(tmp_path, *extra)
    assert settings.fuseki_base == base
    assert settings.data_dir == base / "databases/mesh2027"
    assert settings.index_dir == base / "indexes/mesh2027"
    assert not base.exists()


@pytest.mark.parametrize("dump", [False, True])
def test_jena_children_share_base_and_preserve_parent(tmp_path, monkeypatch, dump):
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    monkeypatch.setenv("FUSEKI_BASE", "parent-value")
    base = tmp_path / "runtime"
    manager = RdfManager(native_settings(tmp_path, "--fuseki-base", str(base)))
    monkeypatch.setattr(manager, "command", lambda arguments: arguments)
    command = [
        sys.executable,
        "-c",
        "import json, os; from pathlib import Path; "
        "data = json.dumps([str(Path.cwd()), os.environ['FUSEKI_BASE']]); "
        "Path('context.json').write_text(data); print(data)",
    ]
    if dump:
        target = caller / "dump.nq.gz"
        manager.dump_gzip(command, target)
        with gzip.open(target, "rt") as stream:
            assert json.load(stream) == [str(base), str(base)]
    else:
        manager.run(*command)
    assert json.loads((base / "context.json").read_text()) == [str(base), str(base)]
    assert Path.cwd() == caller
    assert os.environ["FUSEKI_BASE"] == "parent-value"


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("location", ["filename", "relative", "absolute"])
def test_preparation_input_paths(tmp_path, monkeypatch, location, override):
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    settings = native_settings(tmp_path, "--fuseki-base", str(tmp_path / "runtime"))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    data = settings.instance_dir / "_data"
    if override:
        data = tmp_path / "external-data"
        monkeypatch.setenv("MTW_DATA_DIR", str(data))
    paths = {
        "mesh": Path("mesh.nt"),
        "backup": Path("snapshot.nq.gz"),
        "translations": Path("translation.nt"),
    }
    if location == "relative":
        paths = {name: Path("inputs") / path for name, path in paths.items()}
        expected = data / "inputs"
    elif location == "absolute":
        paths = {name: tmp_path / "external" / path for name, path in paths.items()}
        expected = tmp_path / "external"
    else:
        expected = data / "imports/rdf"
        # A caller file must not shadow the selected instance's input file.
        (caller / "mesh.nt").touch()
    args = argparse.Namespace(
        year=2027,
        source_ns=None,
        operation="update",
        **paths,
        management_db=Path("management.bak"),
    )
    rdf_arguments(settings, args)
    assert args.mesh == expected / "mesh.nt"
    assert args.backup == expected / "snapshot.nq.gz"
    assert args.translations == expected / "translation.nt"
    assert args.management_db == caller / "management.bak"


@pytest.mark.parametrize("alternate_prefixes", [False, True])
def test_standalone_ui_keeps_selected_triplestore_and_private_security(
    tmp_path, monkeypatch, alternate_prefixes
):
    from rdflib import Graph, URIRef

    base = tmp_path / "runtime"
    settings = native_settings(tmp_path, "--fuseki-base", str(base))
    if alternate_prefixes:
        settings.assembler.write_text(
            settings.assembler.read_text()
            .replace("tdb2:", "db:")
            .replace("text:", "txt:"),
            encoding="utf-8",
        )
    manager = RdfManager(settings)
    (manager.database_dir / "Data-0001").mkdir(parents=True)
    manager.index_dir.mkdir(parents=True)
    (manager.index_dir / "segments_1").touch()
    security = base / "shiro.ini"
    security.write_text("private security", encoding="utf-8")
    original = settings.assembler.read_bytes()
    calls = []

    class Process:
        returncode = 0

        def wait(self):
            return 0

    @contextmanager
    def launch(command, **kwargs):
        calls.append((command, kwargs))
        yield Process()

    monkeypatch.setattr(rdf, "child", launch)
    manager.serve(ui=True)
    command, options = calls[0]
    assert options["cwd"] == base / "mtw-dev"
    assert options["env"]["FUSEKI_BASE"] == str(base / "mtw-dev")
    assert f"--conf={manager.CONFIG}" in command
    graph = Graph().parse(manager.CONFIG, format="turtle")
    for predicate, expected in (
        ("http://jena.apache.org/2016/tdb#location", manager.database_dir),
        ("http://jena.apache.org/text#directory", manager.index_dir),
    ):
        assert [str(value) for value in graph.objects(None, URIRef(predicate))] == [
            expected.as_posix()
        ]
    assert settings.assembler.read_bytes() == original
    assert security.read_text() == "private security"
    assert (base / "mtw-dev/shiro.ini").read_text() == "[urls]\n/** = anon\n"


@pytest.mark.parametrize("mesh_kind", ["unversioned", "plain", "gzip"])
@pytest.mark.parametrize("operation", ["clean", "ensure", "update"])
def test_native_preparation_normalizes_mesh(
    arguments, tmp_path, monkeypatch, mesh_kind, operation
):
    monkeypatch.chdir(tmp_path)
    settings = native_settings(tmp_path)
    manager = RdfManager(settings)
    manager.DATA.mkdir(parents=True)
    arguments.operation = operation
    arguments.year = 2027
    namespace = "http://id.nlm.nih.gov/mesh/"
    mesh_content = (
        f'<{namespace}2027/D1> <{namespace}vocab#label> "New English" .\n'
        f"<{namespace}2026/D2> <urn:related> <{namespace}2027/D1> .\n"
        f"<{namespace}D3> <urn:related> <{namespace}D4> .\n"
    )
    expected_content = mesh_content.replace(namespace + "2027/", namespace).replace(
        namespace + "2026/", namespace
    )
    if mesh_kind == "unversioned":
        mesh_content = expected_content
    if mesh_kind == "gzip":
        arguments.mesh = arguments.mesh.with_suffix(".nt.gz")
        with gzip.open(arguments.mesh, "wt", encoding="utf-8") as output:
            output.write(mesh_content)
    else:
        arguments.mesh.write_text(mesh_content, encoding="utf-8")
    original_mesh = arguments.mesh.read_bytes()
    mesh_sha256 = manager.fingerprint(arguments.mesh)
    if operation == "update":
        arguments.backup = tmp_path / "backup.nq.gz"
        with gzip.open(arguments.backup, "wt", encoding="utf-8") as output:
            output.write(
                '<urn:old> <urn:english> "Old English" .\n'
                '<urn:old> <http://www.medvik.cz/schema/mesh/vocab/#label> "Překlad"@cs .\n'
            )
    calls = []

    def run(*command):
        calls.append(command)
        if command[0] == "tdb2.tdbloader":
            assert command[1] == f"--loc={settings.data_dir}"
            if mesh_kind == "unversioned":
                assert command[2] == str(arguments.mesh)
                loaded_mesh = Path(command[2]).read_text(encoding="utf-8")
            else:
                assert command[2] != str(arguments.mesh)
                with gzip.open(command[2], "rt", encoding="utf-8") as stream:
                    loaded_mesh = stream.read()
            assert loaded_mesh == expected_content
            if operation == "update":
                with gzip.open(command[3], "rt", encoding="utf-8") as stream:
                    translation = stream.read()
                assert "Překlad" in translation
                assert "Old English" not in translation
            else:
                assert len(command) == 3

    class Process:
        def wait(self):
            return 0

    @contextmanager
    def query(command, stdout, **kwargs):
        assert f"--loc={settings.data_dir}" in command
        assert kwargs["cwd"] == settings.fuseki_base
        assert kwargs["env"]["FUSEKI_BASE"] == str(settings.fuseki_base)
        stdout.write("?resource\n")
        yield Process()

    monkeypatch.setattr(manager, "run", run)
    monkeypatch.setattr(manager, "command", lambda args: args)
    monkeypatch.setattr(rdf, "child", query)
    original = settings.assembler.read_bytes()
    if operation == "ensure":
        monkeypatch.setattr(manager, "set_owner", lambda root: None)
        manager.ensure(arguments)
    else:
        manager.prepare(arguments)
    assert any("jena.textindexer" in command for command in calls)
    assert any(f"--desc={settings.assembler}" in command for command in calls)
    assert settings.assembler.read_bytes() == original
    assert json.loads((settings.data_dir / "ready.json").read_text())["year"] == 2027
    assert not (settings.data_dir / "preparing").exists()
    assert (settings.data_dir / "missing-source.tsv").is_file() == (
        operation == "update"
    )
    assert not (settings.instance_dir / "rdf").exists()
    if operation == "update":
        assert arguments.backup.exists()
    assert arguments.mesh.read_bytes() == original_mesh
    metadata = json.loads((settings.data_dir / "ready.json").read_text())
    assert metadata["inputs"][0] == {
        "name": arguments.mesh.name,
        "sha256": mesh_sha256,
    }
    if operation == "update":
        assert metadata["inputs"][1] == {
            "name": arguments.backup.name,
            "sha256": manager.fingerprint(arguments.backup),
        }
    mesh_input = next(call[2] for call in calls if call[0] == "tdb2.tdbloader")
    assert ("riot", "--validate", mesh_input) in calls
    if mesh_kind != "unversioned":
        assert not Path(mesh_input).exists()


@pytest.mark.parametrize("component", ["database", "index"])
def test_native_update_preserves_nonempty_destinations(
    arguments, tmp_path, monkeypatch, component
):
    monkeypatch.chdir(tmp_path)
    manager = RdfManager(native_settings(tmp_path))
    manager.DATA.mkdir(parents=True)
    destination = manager.database_dir if component == "database" else manager.index_dir
    destination.mkdir(parents=True, exist_ok=True)
    retained = destination / "existing"
    retained.write_bytes(b"retained")
    monkeypatch.setattr(
        manager, "run", lambda *args: pytest.fail("No import may start")
    )
    with pytest.raises(ValueError, match="not empty"):
        manager.prepare(arguments)
    assert retained.read_bytes() == b"retained"
    assert not (manager.DATA / "preparing").exists()


def test_standalone_serve_accepts_existing_store_without_metadata(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    settings = native_settings(tmp_path)
    manager = RdfManager(settings)
    (manager.database_dir / "Data-0001").mkdir(parents=True)
    manager.index_dir.mkdir(parents=True)
    (manager.index_dir / "segments_1").touch()
    calls = []
    monkeypatch.setattr(manager, "run", lambda *args, **kwargs: calls.append(args))
    original = settings.assembler.read_bytes()
    manager.serve()
    assert f"--conf={settings.assembler}" in calls[0]
    assert settings.assembler.read_bytes() == original
    assert not (manager.DATA / "ready.json").exists()
    assert not (settings.instance_dir / "rdf").exists()


@pytest.mark.parametrize("operation", ["serve", "backup", "backup_rdf"])
@pytest.mark.parametrize("state", ["empty", "incomplete", "stale-metadata"])
def test_standalone_refuses_unusable_store(tmp_path, monkeypatch, operation, state):
    monkeypatch.chdir(tmp_path)
    manager = RdfManager(native_settings(tmp_path))
    manager.DATA.mkdir(parents=True)
    if state == "incomplete":
        (manager.database_dir / "Data-0001").mkdir()
        (manager.DATA / "preparing").touch()
    elif state == "stale-metadata":
        (manager.DATA / "ready.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(manager, "run", lambda *args: pytest.fail("No Java may start"))
    monkeypatch.setattr(
        manager, "dump_gzip", lambda *args: pytest.fail("No dump may start")
    )
    with pytest.raises(ValueError, match="incomplete|No existing TDB2 triplestore"):
        if operation == "serve":
            manager.serve()
        else:
            getattr(manager, operation)("unused")


def test_standalone_serve_refuses_missing_index(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manager = RdfManager(native_settings(tmp_path))
    (manager.database_dir / "Data-0001").mkdir(parents=True)
    monkeypatch.setattr(manager, "run", lambda *args: pytest.fail("No Java may start"))
    with pytest.raises(ValueError, match="Check text:directory"):
        manager.serve()


@pytest.mark.parametrize("bundle", [False, True])
def test_standalone_backup_accepts_store_without_metadata(
    tmp_path, monkeypatch, bundle
):
    monkeypatch.chdir(tmp_path)
    manager = RdfManager(native_settings(tmp_path))
    (manager.database_dir / "Data-0001").mkdir(parents=True)
    original = manager.CONFIG.read_bytes()
    calls = []

    def dump(command, target):
        calls.append(command)
        target.write_bytes(b"synthetic RDF dump")

    def sqlite(source, name, directory):
        (directory / name).write_bytes(b"synthetic SQLite snapshot")

    monkeypatch.setattr(manager, "dump_gzip", dump)
    monkeypatch.setattr(manager, "restore_management", sqlite)
    if bundle:
        manager.backup("standalone")
        metadata = json.loads(
            (manager.settings.backup_dir / "sets/standalone/rdf.json").read_text()
        )
        assert metadata["operation"] == "standalone"
        assert metadata["year"] is None
        assert metadata["source_ns"] is None
        assert len(calls) == 2
    else:
        manager.backup_rdf("standalone.nq.gz")
        assert (manager.settings.backup_dir / "rdf/standalone.nq.gz").is_file()
        assert len(calls) == 1
    assert all(f"--loc={manager.database_dir}" in command for command in calls)
    assert not (manager.DATA / "ready.json").exists()
    assert manager.CONFIG.read_bytes() == original


def test_standalone_ensure_does_not_reload_unmarked_store(
    arguments, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    manager = RdfManager(native_settings(tmp_path))
    (manager.database_dir / "Data-0001").mkdir(parents=True)
    monkeypatch.setattr(
        manager, "prepare", lambda *args: pytest.fail("No reload may start")
    )
    with pytest.raises(ValueError, match="ensure cannot verify"):
        manager.ensure(arguments)


@pytest.mark.parametrize("source", ["ini", "environment", "override", "cli"])
def test_custom_assembler_configuration_precedence(tmp_path, monkeypatch, source):
    settings = native_settings(tmp_path)
    custom = settings.assembler.with_name("mesh-custom.ttl")
    custom.write_text(settings.assembler.read_text(), encoding="utf-8")
    config = tmp_path / "mtw.ini"
    config.write_text(
        "[management]\nASSEMBLER=instance/conf/mesh-custom.ttl\n", encoding="utf-8"
    )
    extra = ["--config", str(config)]
    if source != "ini":
        config.write_text("[management]\nASSEMBLER=missing.ttl\n", encoding="utf-8")
        monkeypatch.setenv("MTW_ASSEMBLER", str(custom))
    if source in {"override", "cli"}:
        monkeypatch.setenv("MTW_ASSEMBLER", "missing.ttl")
        extra.extend(["--set", "management.ASSEMBLER=instance/conf/mesh-custom.ttl"])
    if source == "cli":
        extra = [
            "--config",
            str(config),
            "--set",
            "management.ASSEMBLER=missing.ttl",
            "--assembler",
            str(custom),
        ]
    selected = native_settings(tmp_path, *extra)
    assert selected.assembler == custom
    assert selected.data_dir == tmp_path / "databases/mesh2027"
    assert selected.index_dir == tmp_path / "indexes/mesh2027"


@pytest.mark.parametrize(
    "name,source",
    [
        ("ASSEMBLER_PATHS", "ini"),
        ("ASSEMBLER_PATHS", "environment"),
        ("DATA_DIR", "ini"),
    ],
)
def test_obsolete_storage_settings_fail_with_guidance(
    tmp_path, monkeypatch, name, source
):
    extra = []
    if source == "environment":
        monkeypatch.setenv("MTW_" + name, "false")
    else:
        config = tmp_path / "mtw.ini"
        config.write_text(f"[management]\n{name}=false\n", encoding="utf-8")
        extra = ["--config", str(config)]
    with pytest.raises(
        ValueError, match="no longer supported.*assembler and FUSEKI_BASE"
    ):
        native_settings(tmp_path, *extra)


def test_previous_storage_layout_is_not_silently_reinitialized(tmp_path):
    base = tmp_path / "runtime"
    generation = base / "database/Data-0001"
    generation.mkdir(parents=True)
    retained = generation / "existing"
    retained.write_bytes(b"retained")
    marker = base / "ready.json"
    marker.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="previous storage layout"):
        native_settings(tmp_path, "--fuseki-base", str(base))
    assert retained.read_bytes() == b"retained"
    assert marker.read_text() == "{}"
    assert not (base / "databases").exists()


def test_existing_legacy_paths_must_match_dataset(tmp_path):
    base = tmp_path / "runtime"
    (base / "database/Data-0001").mkdir(parents=True)
    (base / "ready.json").write_text("{}", encoding="utf-8")
    settings = native_settings(tmp_path)
    custom = settings.assembler.with_name("mesh-existing.ttl")
    custom.write_text(
        settings.assembler.read_text()
        .replace("databases/mesh2027", "database")
        .replace("indexes/mesh2027", "index"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="must be 'databases/mesh2027'"):
        native_settings(
            tmp_path, "--fuseki-base", str(base), "--assembler", str(custom)
        )


def test_legacy_incomplete_preparation_is_rejected(tmp_path):
    base = tmp_path / "runtime"
    base.mkdir()
    (base / "preparing").touch()
    with pytest.raises(ValueError, match="Legacy RDF preparation is incomplete"):
        native_settings(tmp_path, "--fuseki-base", str(base))
    assert list(base.iterdir()) == [base / "preparing"]


def test_standalone_configuration_does_not_require_assembler_for_instance_commands(
    tmp_path,
):
    config = tmp_path / "mtw.ini"
    config.write_text("[management]\nASSEMBLER=missing.ttl\n", encoding="utf-8")
    common, command = parser()
    options, rest = common.parse_known_args(
        ["--config", str(config), "instance", "validate"]
    )
    selected = resolve(command.parse_args(rest, namespace=options))
    assert selected.index_dir is None
    assert not selected.assembler.exists()
