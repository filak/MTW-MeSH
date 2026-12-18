"""Shared RIOT input preparation preserves statements and public outputs."""

import gzip
from unittest.mock import Mock

import pytest
from rdflib import Graph, Literal, URIRef

from mtw import cli
from mtw.rdf_io import Riot, prepare_ntriples

pytestmark = pytest.mark.usefixtures("isolated_tool_log")

SUFFIXES = [
    ".nt",
    ".nt.gz",
    ".ttl",
    ".ttl.gz",
    ".nq",
    ".nq.gz",
    ".NT.GZ",
    ".TTL.GZ",
    ".NQ.GZ",
]
TRANSLATION = "http://www.medvik.cz/schema/mesh/vocab/#label"


def source_file(tmp_path, suffix):
    source = tmp_path / ("source" + suffix)
    first = f'<http://example.test/s> <{TRANSLATION}> "Překlad"@cs'
    second = '<http://example.test/s> <http://example.test/p> "line\\nbreak"'
    if suffix.lower().startswith(".ttl"):
        content = first + ' ; <http://example.test/p> """line\nbreak""" .\n'
    elif suffix.lower().startswith(".nq"):
        content = first + " <http://example.test/graph> .\n" + second + " .\n"
    else:
        content = first + " .\n" + second + " .\n"
    content += '<http://example.test/s> <http://example.test/text> "<http://example.test/in-literal>" .\n'
    opener = gzip.open if suffix.lower().endswith(".gz") else open
    with opener(source, "wt", encoding="utf-8", newline="\n") as stream:
        stream.write(content)
    return source


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_preparation_keeps_all_statements(tmp_path, fake_riot, suffix):
    source = source_file(tmp_path, suffix)
    original = source.read_bytes()
    riot = Riot.from_options()
    target = tmp_path / "prepared.nt.gz"
    prepared = prepare_ntriples(source, target, riot.run, riot.dump_gzip)
    opener = gzip.open if prepared.suffix == ".gz" else open
    with opener(prepared, "rb") as stream:
        graph = Graph().parse(stream, format="nt")
    assert len(graph) == 3
    assert Literal("Překlad", lang="cs") in graph.objects()
    assert Literal("line\nbreak") in graph.objects()
    assert Literal("<http://example.test/in-literal>") in graph.objects()
    assert fake_riot
    assert source.read_bytes() == original
    assert not list(tmp_path.glob(".mtw-*"))


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_tools_extract_all_input_formats(tmp_path, monkeypatch, fake_riot, suffix):
    source = source_file(tmp_path, suffix)
    prefix = tmp_path / "translation"
    monkeypatch.setenv("MTW_CONFIG", str(tmp_path / "missing.ini"))
    assert cli.main(["tools", "nt2trx", str(source), "--out", str(prefix)]) == 0
    output = next(tmp_path.glob("translation_*.nt.gz"))
    with gzip.open(output, "rb") as stream:
        graph = Graph().parse(stream, format="nt")
    assert list(graph) == [
        (
            URIRef("http://example.test/s"),
            URIRef(TRANSLATION),
            Literal("Překlad", lang="cs"),
        )
    ]


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_namespace_update_keeps_literal_text(tmp_path, fake_riot, suffix):
    source = source_file(tmp_path, suffix)
    target = tmp_path / "updated.nt.gz"
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(source),
                "http://example.test/",
                "http://changed.test/",
                str(target),
            ]
        )
        == 0
    )
    with gzip.open(target, "rb") as stream:
        graph = Graph().parse(stream, format="nt")
    assert all(
        str(subject).startswith("http://changed.test/") for subject in graph.subjects()
    )
    assert Literal("line\nbreak") in graph.objects()
    assert Literal("<http://example.test/in-literal>") in graph.objects()


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_bad_rdf_keeps_existing_tool_output(tmp_path, fake_riot, suffix):
    source = tmp_path / ("broken" + suffix)
    opener = gzip.open if suffix.lower().endswith(".gz") else open
    with opener(source, "wt", encoding="utf-8") as stream:
        stream.write(
            '<http://example.test/s> <http://example.test/p> "ok" .\nbroken RDF\n'
        )
    target = tmp_path / "out.nt.gz"
    target.write_bytes(b"previous result")
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(source),
                "http://example.test/",
                "http://changed.test/",
                str(target),
            ]
        )
        == 1
    )
    assert target.read_bytes() == b"previous result"


def test_unsupported_format_does_not_run_java(tmp_path):
    source = tmp_path / "input.json"
    source.write_text("{}", encoding="utf-8")
    run = Mock(side_effect=AssertionError("Java must not run"))
    with pytest.raises(ValueError, match="Supported RDF inputs"):
        prepare_ntriples(source, tmp_path / "out.nt.gz", run, run)
    run.assert_not_called()


def test_interrupted_flattening_removes_temporary_files(
    tmp_path, fake_riot, monkeypatch
):
    from mtw import rdf_io

    source = source_file(tmp_path, ".nq")
    target = tmp_path / "prepared.nt.gz"
    monkeypatch.setattr(rdf_io, "write_triples", Mock(side_effect=KeyboardInterrupt))
    riot = Riot.from_options()
    with pytest.raises(KeyboardInterrupt):
        prepare_ntriples(source, target, riot.run, riot.dump_gzip)
    assert list(tmp_path.iterdir()) == [source]


def test_namespace_update_changes_datatypes_only_as_iris(tmp_path, fake_riot):
    source = tmp_path / "typed.nt"
    source.write_text(
        '<http://old.test/s> <http://old.test/p> "<http://old.test/text>"^^<http://old.test/datatype> .\n',
        encoding="utf-8",
    )
    target = tmp_path / "updated.nt.gz"
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(source),
                "http://old.test/",
                "http://new.test/",
                str(target),
            ]
        )
        == 0
    )
    with gzip.open(target, "rb") as stream:
        graph = Graph().parse(stream, format="nt")
    assert list(graph) == [
        (
            URIRef("http://new.test/s"),
            URIRef("http://new.test/p"),
            Literal(
                "<http://old.test/text>", datatype=URIRef("http://new.test/datatype")
            ),
        )
    ]


def test_riot_runtime_uses_cli_before_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MTW_JAVA", "environment-java")
    monkeypatch.setenv("JENA_HOME", str(tmp_path / "environment-jena"))
    riot = Riot.from_options(
        "selected-java", tmp_path / "selected-jena", '-Xmx1g -Dmessage="two words"'
    )
    assert riot.java == "selected-java"
    assert riot.jena_home == tmp_path / "selected-jena"
    assert riot.java_options == ("-Xmx1g", "-Dmessage=two words")


def test_uppercase_turtle_keeps_the_original_base(tmp_path, fake_riot):
    source = tmp_path / "relative.TTL.GZ"
    with gzip.open(source, "wt", encoding="utf-8") as stream:
        stream.write('<relative/s> <relative/p> "value" .\n')
    riot = Riot.from_options()
    prepared = prepare_ntriples(
        source, tmp_path / "prepared.nt.gz", riot.run, riot.dump_gzip
    )
    with gzip.open(prepared, "rb") as stream:
        graph = Graph().parse(stream, format="nt")
    assert list(graph) == [
        (
            URIRef(tmp_path.as_uri() + "/relative/s"),
            URIRef(tmp_path.as_uri() + "/relative/p"),
            Literal("value"),
        )
    ]


@pytest.mark.parametrize("operation", ["update-ns", "extract-deleted", "nt2trx"])
def test_tools_cannot_replace_the_original_rdf(tmp_path, fake_riot, operation):
    source = source_file(tmp_path, ".ttl")
    original = source.read_bytes()
    if operation == "update-ns":
        args = [str(source), "http://old.test/", "http://new.test/", str(source)]
    elif operation == "extract-deleted":
        args = [str(source), str(tmp_path / "report.txt"), "--out", str(source)]
    else:
        from datetime import date

        source.rename(tmp_path / f"trx_{date.today().isoformat()}.nt.gz")
        source = tmp_path / f"trx_{date.today().isoformat()}.nt.gz"
        args = [str(source), "--out", str(tmp_path / "trx")]
    assert cli.main(["tools", operation, *args]) == 1
    assert source.read_bytes() == original
    assert not fake_riot
