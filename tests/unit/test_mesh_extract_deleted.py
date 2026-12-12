"""Offline checks for streaming deleted-MeSH extraction and safe output."""

import csv
import gzip
import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.exceptions import ParserError
from rdflib.namespace import RDF, RDFS

BASE = "http://id.nlm.nih.gov/mesh/"


@pytest.fixture
def extractor():
    path = Path(__file__).resolve().parents[2] / "src/tools/mesh-extract-deleted.py"
    spec = importlib.util.spec_from_file_location("mesh_extract_deleted", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def inputs(tmp_path):
    report = tmp_path / "deleted.tsv"
    with report.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(["Language", "DescriptorUI", "ConceptUI", "String"])
        writer.writerows(
            [
                ["ENG", "D1", "M1", 'A "quoted" term\\path'],
                ["ENG", "D1", "M1", 'A "quoted" term\\path'],
                ["ENG", "D2", "", "Second"],
                ["CZE", "D3", "M3", "Excluded"],
            ]
        )
    return tmp_path / "source.nt.gz", report, tmp_path / "output.nt"


def write_gzip(path, text):
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        stream.write(text)


def test_report_uses_unique_english_identifiers_and_terms(extractor, inputs):
    _, report, _ = inputs
    identifiers, terms = extractor.process_file(report)
    assert identifiers == {"D1", "D2", "M1"}
    assert terms == {"D1": {'A "quoted" term\\path'}, "D2": {"Second"}}


def test_single_pass_preserves_rdf_and_source_order(extractor, inputs, monkeypatch):
    source, report, output = inputs
    label = Literal('A "quoted" term\\path', lang="en").n3()
    unchanged = [
        f'<{BASE}D2>\t<{RDFS.label}>\t"Second"@cs .\n',
        f"<{BASE}M1> <{RDF.type}> <http://example.org/Concept> .\n",
        f'<{BASE}D1> <{BASE}vocab#number> "01"^^<http://www.w3.org/2001/XMLSchema#integer> .\n',
    ]
    write_gzip(
        source,
        "# comment\n\n"
        + unchanged[0]
        + f'<{BASE}D3> <{RDFS.label}> "Excluded"@en .\n'
        + f'<{BASE}D1> <http://example.org/ignored> "ignored" .\n'
        + f"<{BASE}D1> <{RDFS.label}> {label} .\n"
        + unchanged[1]
        + unchanged[2].rstrip("\n"),
    )
    open_archive = Mock(wraps=gzip.open)
    monkeypatch.setattr(extractor.gzip, "open", open_archive)

    total = extractor.extract_deleted(source, report, output)

    open_archive.assert_called_once()
    text = output.read_text(encoding="utf-8")
    for line in unchanged:
        assert line in text
    assert text.startswith(unchanged[0])
    graph = Graph().parse(output, format="nt")
    assert total == len(graph) == 7
    assert (
        URIRef(BASE + "D1"),
        RDFS.label,
        Literal('[OBSOLETE] A "quoted" term\\path', lang="en"),
    ) in graph
    assert all(
        (URIRef(BASE + uid), URIRef(BASE + "vocab#active"), Literal(False)) in graph
        for uid in ("D1", "D2", "M1")
    )
    assert not list(tmp for tmp in output.parent.iterdir() if tmp.suffix == ".part")


@pytest.mark.parametrize("existing", [False, True])
def test_bad_selected_rdf_does_not_publish_partial_output(extractor, inputs, existing):
    source, report, output = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{RDFS.label}> "good"@en .\n'
        f'<{BASE}D1> <{RDFS.label}> "unterminated .\n',
    )
    if existing:
        output.write_bytes(b"previous result")

    with pytest.raises(ParserError):
        extractor.extract_deleted(source, report, output)

    assert (
        output.read_bytes() == b"previous result" if existing else not output.exists()
    )
    assert not list(output.parent.glob("*.part"))


def test_corrupt_gzip_preserves_destination(extractor, inputs):
    source, report, output = inputs
    source.write_bytes(b"not a gzip archive")
    output.write_bytes(b"previous result")

    with pytest.raises(gzip.BadGzipFile):
        extractor.extract_deleted(source, report, output)

    assert output.read_bytes() == b"previous result"
    assert not list(output.parent.glob("*.part"))


def test_iterator_yields_before_reading_later_records(extractor, inputs):
    source, _, _ = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{RDFS.label}> "first" .\n'
        f'<{BASE}D1> <{RDFS.label}> "unterminated .\n',
    )
    records = extractor.query_rdf_stream(source, {"D1"})
    assert str(next(records)[3]) == "first"
    with pytest.raises(ParserError):
        next(records)


@pytest.mark.parametrize("target_index", [0, 1])
def test_cannot_overwrite_input(extractor, inputs, target_index):
    source, report, _ = inputs
    write_gzip(source, "")
    target = inputs[target_index]
    before = target.read_bytes()
    with pytest.raises(ValueError, match="output must differ"):
        extractor.extract_deleted(source, report, target)
    assert target.read_bytes() == before


def test_invalid_report_is_rejected_before_output(extractor, inputs):
    source, report, output = inputs
    report.write_text("Language\tDescriptorUI\nENG\tD1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="deletion report must contain"):
        extractor.extract_deleted(source, report, output)
    assert not output.exists()


def test_no_english_rows_skips_archive(extractor, inputs, monkeypatch):
    source, report, output = inputs
    report.write_text(
        "Language\tDescriptorUI\tConceptUI\tString\nCZE\tD1\tM1\tTerm\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(extractor.gzip, "open", Mock(side_effect=AssertionError))
    assert extractor.extract_deleted(source, report, output) == 0
    assert output.read_bytes() == b""


def test_main_reports_failure(extractor, inputs, monkeypatch, capsys):
    source, report, output = inputs
    monkeypatch.setattr(
        "sys.argv",
        ["mesh-extract-deleted.py", str(source), str(report), "--out", str(output)],
    )
    assert extractor.main() == 1
    captured = capsys.readouterr()
    assert "Extraction failed:" in captured.err
    assert "Saved" not in captured.out
