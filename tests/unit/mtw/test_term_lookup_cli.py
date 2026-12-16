"""CLI preparation publishes the lookup only after loading actual RDF."""

import argparse
from contextlib import contextmanager
import csv
import gzip
import json
import logging
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
from rdflib import Graph
from rdflib.plugins.sparql.parser import parseQuery

from mtw import cli
from mtw.config import defaults_directory, resolve
from mtw.locking import exclusive
from mtw.rdf import RdfManager
from shared.term_lookup import FIELDS, LookupUnavailable

ENGLISH = """
@prefix m: <http://id.nlm.nih.gov/mesh/> .
@prefix v: <http://id.nlm.nih.gov/mesh/vocab#> .
m:D000001 a v:TopicalDescriptor ; v:preferredConcept m:M000001 .
m:Q000001 a v:Qualifier ; v:preferredConcept m:M000002 .
"""
TRANSLATIONS = """
@prefix m: <http://id.nlm.nih.gov/mesh/> .
@prefix t: <http://www.medvik.cz/schema/mesh/vocab/#> .
m:M000001 t:preferredTerm <http://example.test/mesh/00000000-0000-0000-0000-000000000001> .
m:M000002 t:preferredTerm <http://example.test/mesh/00000000-0000-0000-0000-000000000002> .
<http://example.test/mesh/00000000-0000-0000-0000-000000000001> t:prefLabel "Žluč"@cs .
<http://example.test/mesh/00000000-0000-0000-0000-000000000002> t:prefLabel "Qualifier"@cs .
"""


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setenv("FUSEKI_BASE", str(tmp_path / "runtime"))
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "mesh.ttl").write_bytes(
        (defaults_directory() / "conf/mesh.ttl").read_bytes()
    )
    (conf / "norm_chars_table.tsv.txt").write_text(
        "# empty normalization map\n", encoding="utf-8"
    )
    (conf / "mtw.ini").write_text(
        "[appconf]\nTARGET_YEAR=2026\n[sparqlconf]\nTARGET_LANG=cs\n"
        "TARGET_NS=http://example.test/mesh/\n",
        encoding="utf-8",
    )
    common, command = cli.parser()
    options, rest = common.parse_known_args(
        ["--instance-dir", str(tmp_path), "rdf", "rebuild-lookup"]
    )
    args = command.parse_args(rest, namespace=options)
    settings = resolve(args)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    manager = RdfManager(settings)
    state = SimpleNamespace(
        manager=manager,
        settings=settings,
        args=args,
        graph=Graph(),
        failed=False,
        queries=[],
    )

    def run(*arguments):
        if arguments[0] == "tdb2.tdbloader":
            (state.settings.data_dir / "Data-0001").mkdir(exist_ok=True)
            state.graph = Graph()
            for name in arguments[2:]:
                opener = gzip.open if str(name).endswith(".gz") else open
                with opener(name, "rb") as stream:
                    state.graph.parse(stream, format="nt")

    @contextmanager
    def child(arguments, **kwargs):
        assert arguments[0] == "tdb2.tdbquery"
        filename = next(
            value.split("=", 1)[1]
            for value in arguments
            if value.startswith("--query=")
        )
        query = Path(filename).read_text(encoding="utf-8")
        parseQuery(query)
        if "--results=CSV" in arguments:
            state.queries.append(query)
            result = json.loads(state.graph.query(query).serialize(format="json"))
            writer = csv.writer(kwargs["stdout"])
            writer.writerow(FIELDS)
            for row in result["results"]["bindings"]:
                writer.writerow([row[field]["value"] for field in FIELDS])
        else:
            kwargs["stdout"].write("?resource\n")
        yield SimpleNamespace(
            wait=lambda: int(state.failed), returncode=int(state.failed)
        )

    monkeypatch.setattr(manager, "run", run)
    monkeypatch.setattr(manager, "_child", child)
    state.child = child
    return state


def arguments(state, operation):
    english = Graph().parse(data=ENGLISH, format="turtle")
    translation = Graph().parse(data=TRANSLATIONS, format="turtle")
    mesh = state.settings.instance_dir / "english.nt"
    translated = mesh.with_name("translations.nt")
    english.serialize(mesh, format="nt", encoding="utf-8")
    translation.serialize(translated, format="nt", encoding="utf-8")
    args = argparse.Namespace(
        operation=operation,
        mesh=mesh,
        translations=None,
        backup=None,
        year=2026,
        source_ns="http://id.nlm.nih.gov/mesh/",
        management_db=None,
        management_name="mtw.db",
    )
    if operation == "restore":
        args.mesh = None
        args.backup = mesh.with_name("backup.nt")
        (english + translation).serialize(args.backup, format="nt", encoding="utf-8")
    elif operation == "update":
        args.translations = translated
    return args


@pytest.mark.parametrize(
    "operation", ["clean", "restore", "update", "ensure", "update-backup"]
)
def test_each_loading_operation_recreates_lookup(prepared, operation, monkeypatch):
    state = prepared
    args = arguments(state, "update" if operation == "update-backup" else operation)
    old = state.manager.translation_lookup()
    old.rebuild(
        [
            dict(
                group="descriptors",
                lang="cs",
                term="Old",
                concept="Old",
                descriptor="Old",
                label="Obsolete",
                preferred="false",
            )
        ]
    )
    if operation == "update-backup":
        args.backup, args.translations = args.translations, None

        def extract(source, target):
            with gzip.open(target, "wb") as stream:
                stream.write(source.read_bytes())

        monkeypatch.setattr(state.manager, "extract_translation", extract)
    if operation == "ensure":
        state.manager.ensure(args)
    else:
        state.manager.prepare(args)
    lookup = state.manager.translation_lookup()
    lookup.require_ready()
    assert not lookup.conflicts("descriptors", ["Obsolete"])
    translated = operation not in {"clean", "ensure"}
    assert bool(lookup.conflicts("descriptors", ["žluč"])) == translated
    assert bool(lookup.conflicts("qualifiers", ["qualifier"])) == translated
    if translated:
        assert (
            lookup.conflicts("descriptors", ["žluč"])["žluč"][0]["preferred"] == "true"
        )
    marker = json.loads((state.manager.DATA / "ready.json").read_text(encoding="utf-8"))
    assert (
        marker["generation"]
        == json.loads(lookup.state_path.read_text(encoding="utf-8"))["generation"]
    )
    assert not (state.manager.DATA / "preparing").exists()
    assert len(state.queries) == 1
    reports = list(lookup.directory.glob("mesh-duplicates_*.csv"))
    assert len(reports) == 1
    with reports[0].open(encoding="utf-8-sig", newline="") as stream:
        assert "comparison_key" in csv.DictReader(stream).fieldnames


def test_lookup_failure_keeps_preparation_incomplete(prepared):
    state = prepared
    state.failed = True
    with pytest.raises(subprocess.CalledProcessError):
        state.manager.prepare(arguments(state, "restore"))
    assert not (state.manager.DATA / "ready.json").exists()
    assert (state.manager.DATA / "preparing").is_file()
    with pytest.raises(LookupUnavailable):
        state.manager.translation_lookup().require_ready()
    assert not list(
        state.manager.translation_lookup().directory.glob("*-duplicates_*.csv")
    )


def test_explicit_rebuild_reports_both_groups_and_retains_previous_report(
    prepared, caplog
):
    state = prepared
    (state.manager.DATA / "Data-0001").mkdir()
    state.graph.parse(data=ENGLISH + TRANSLATIONS, format="turtle")
    state.graph.parse(
        data="""
@prefix m: <http://id.nlm.nih.gov/mesh/> .
@prefix t: <http://www.medvik.cz/schema/mesh/vocab/#> .
m:M000001 t:term <http://example.test/mesh/00000000-0000-0000-0000-000000000003> .
m:M000002 t:term <http://example.test/mesh/00000000-0000-0000-0000-000000000004> .
<http://example.test/mesh/00000000-0000-0000-0000-000000000003> t:prefLabel "žluč"@cs .
<http://example.test/mesh/00000000-0000-0000-0000-000000000004> t:prefLabel "QUALIFIER"@cs .
""",
        format="turtle",
    )
    with caplog.at_level(logging.INFO):
        state.manager.rebuild_term_lookup()
        state.manager.rebuild_term_lookup()
    reports = list(
        state.manager.translation_lookup().directory.glob("*-duplicates_*.csv")
    )
    assert len(reports) == 2
    for report in reports:
        assert str(report) in caplog.text
        with report.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 4
        assert {row["record_group"] for row in rows} == {"descriptors", "qualifiers"}
        assert {row["label"] for row in rows} == {
            "Žluč",
            "žluč",
            "Qualifier",
            "QUALIFIER",
        }
    assert "2 existing duplicate label groups" in caplog.text


def test_report_failure_prevents_successful_preparation(prepared, monkeypatch):
    from shared.term_lookup import TermLookup

    def fail(*args):
        raise OSError("Synthetic report failure")

    monkeypatch.setattr(TermLookup, "write_duplicate_report", fail)
    with pytest.raises(OSError, match="Synthetic report failure"):
        prepared.manager.prepare(arguments(prepared, "restore"))
    assert not (prepared.manager.DATA / "ready.json").exists()
    assert (prepared.manager.DATA / "preparing").is_file()


def test_completed_ensure_does_not_modify_lookup(prepared, monkeypatch):
    state = prepared
    args = arguments(state, "clean")
    state.manager.prepare(args)
    lookup = state.manager.translation_lookup()
    before = lookup.path.read_bytes(), lookup.state_path.read_bytes()
    reports = list(lookup.directory.glob("*-duplicates_*.csv"))
    monkeypatch.setattr(
        state.manager,
        "rebuild_term_lookup",
        lambda *a, **k: pytest.fail("ensure must stay read-only"),
    )
    args.operation = "ensure"
    state.manager.ensure(args)
    assert before == (lookup.path.read_bytes(), lookup.state_path.read_bytes())
    assert reports == list(lookup.directory.glob("*-duplicates_*.csv"))


def test_explicit_rebuild_uses_stopped_service_and_instance_locks(
    prepared, monkeypatch
):
    state = prepared
    (state.manager.DATA / "Data-0001").mkdir()
    stopped = []
    monkeypatch.setattr(
        cli, "require_fuseki_stopped", lambda settings: stopped.append(True)
    )
    monkeypatch.setattr(cli, "RdfManager", lambda settings: state.manager)
    with exclusive(state.settings.instance_dir / ".app.lock"):
        with pytest.raises(BlockingIOError):
            cli.dispatch(state.settings, state.args)
    assert not state.queries
    state.graph.parse(data=ENGLISH + TRANSLATIONS, format="turtle")
    cli.dispatch(state.settings, state.args)
    assert state.manager.translation_lookup().conflicts("qualifiers", ["Qualifier"])
    assert len(stopped) == 2
    assert not (state.manager.DATA / "ready.json").exists()


def test_rebuild_command_accepts_no_loading_arguments():
    _, parser = cli.parser()
    with pytest.raises(SystemExit) as error:
        parser.parse_args(["rdf", "rebuild-lookup", "--backup", "input.nt"])
    assert error.value.code == 2


def test_instance_preparation_preserves_docker_mutex_files(prepared):
    from mtw.instance import InstanceManager

    manager = InstanceManager(prepared.settings)
    manager.prepare()
    root = prepared.settings.instance_dir
    assert (root / "_data/lookups").is_dir()
    for name in (".app.lock", ".worker.lock", ".setup.lock"):
        path = root / name
        assert path.is_file()
        before = path.stat().st_ino
        with exclusive(path):
            manager.prepare()
        assert path.stat().st_ino == before
