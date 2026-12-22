"""Offline checks for streaming deleted-MeSH extraction and safe output."""

import csv
import gzip
from unittest.mock import Mock

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.exceptions import ParserError
from rdflib.namespace import RDF, RDFS

BASE = "http://id.nlm.nih.gov/mesh/"


@pytest.fixture
def extractor():
    from mtw import extract_deleted

    return extract_deleted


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


def test_preserves_rdf_and_source_order(extractor, inputs, monkeypatch):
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

    assert open_archive.call_count >= 1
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


def test_no_english_rows_still_retains_inactive_backup_records(extractor, inputs):
    source, report, output = inputs
    report.write_text(
        "Language\tDescriptorUI\tConceptUI\tString\nCZE\tD1\tM1\tTerm\n",
        encoding="utf-8",
    )
    write_gzip(
        source,
        f'<{BASE}D4> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n',
    )
    assert extractor.extract_deleted(source, report, output) == 1
    assert URIRef(BASE + "D4") in Graph().parse(output, format="nt").subjects()


def test_without_report_retains_inactive_records_and_linked_data(extractor, inputs):
    source, _, output = inputs
    write_gzip(
        source,
        f'<{BASE}T1> <{BASE}vocab#prefLabel> "Old term"@en .\n'
        f"<{BASE}M1> <{BASE}vocab#preferredTerm> <{BASE}T1> .\n"
        f"<{BASE}D1> <{BASE}vocab#preferredConcept> <{BASE}M1> .\n"
        f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
        f'<{BASE}D2> <{RDFS.label}> "Unrelated active record"@en .\n'
        f'<{BASE}D1> <http://www.medvik.cz/schema/mesh/vocab/#label> "Translation"@cs .\n',
    )
    extractor.extract_deleted(source, None, output)
    graph = Graph().parse(output, format="nt")
    assert len(graph) == 4
    assert Literal("Old term", lang="en") in graph.objects()
    assert Literal("Unrelated active record", lang="en") not in graph.objects()
    assert Literal("Translation", lang="cs") not in graph.objects()


def test_report_adds_new_deletions_and_replaces_active_true(extractor, inputs):
    source, report, output = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{RDFS.label}> "Old"@en .\n'
        f"<{BASE}M1> <{RDF.type}> <{BASE}vocab#Concept> .\n"
        f'<{BASE}D2> <{RDFS.label}> "Second"@en .\n'
        f'<{BASE}D2> <{BASE}vocab#active> "true"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
        f'<{BASE}D4> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n',
    )
    extractor.extract_deleted(source, report, output)
    graph = Graph().parse(output, format="nt")
    active = URIRef(BASE + "vocab#active")
    for identifier in ("D1", "M1", "D2", "D4"):
        assert list(graph.objects(URIRef(BASE + identifier), active)) == [
            Literal(False)
        ]
    assert Literal("[OBSOLETE] Second", lang="en") in graph.objects()


def test_current_source_wins_for_shared_concepts_and_terms(extractor, inputs):
    source, _, output = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
        f"<{BASE}D1> <{BASE}vocab#concept> <{BASE}M1> .\n"
        f"<{BASE}M1> <{BASE}vocab#term> <{BASE}T1> .\n"
        f'<{BASE}T1> <{RDFS.label}> "Stale label"@en .\n',
    )
    current = output.with_name("current.nt")
    current.write_text(f'<{BASE}T1> <{RDFS.label}> "Current label"@en .\n')
    extractor.extract_deleted(source, None, output, current_source=current)
    graph = Graph().parse(output, format="nt")
    assert len(graph) == 3
    assert not list(graph.triples((URIRef(BASE + "T1"), None, None)))
    assert (
        URIRef(BASE + "M1"),
        URIRef(BASE + "vocab#term"),
        URIRef(BASE + "T1"),
    ) in graph


def test_active_status_conflict_preserves_output(extractor, inputs):
    source, _, output = inputs
    inactive = f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
    write_gzip(source, inactive)
    current = output.with_name("current.nt")
    current.write_text(inactive.replace('"false"', '"true"'))
    output.write_bytes(b"previous result")
    with pytest.raises(ValueError, match="Inactive status conflicts.*D1"):
        extractor.extract_deleted(source, None, output, current_source=current)
    assert output.read_bytes() == b"previous result"


def test_report_missing_backup_identifiers_fails(extractor, inputs):
    source, report, output = inputs
    write_gzip(source, f'<{BASE}D1> <{RDFS.label}> "Old"@en .\n')
    with pytest.raises(ValueError, match="Deletion report identifiers missing.*D2.*M1"):
        extractor.extract_deleted(source, report, output)
    assert not output.exists()


def test_missing_linked_resource_does_not_publish_output(extractor, inputs):
    source, _, output = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
        f"<{BASE}D1> <{BASE}vocab#concept> <{BASE}M1> .\n",
    )
    output.write_bytes(b"previous result")
    with pytest.raises(ValueError, match="Linked MeSH resources missing.*M1"):
        extractor.extract_deleted(source, None, output)
    assert output.read_bytes() == b"previous result"
    assert not list(output.parent.glob("*.part"))


def test_current_source_can_supply_a_missing_linked_resource(extractor, inputs):
    source, _, output = inputs
    write_gzip(
        source,
        f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
        f"<{BASE}D1> <{BASE}vocab#concept> <{BASE}M1> .\n",
    )
    current = output.with_name("current.nt")
    current.write_text(f'<{BASE}M1> <{RDFS.label}> "Current concept"@en .\n')
    assert extractor.extract_deleted(source, None, output, current_source=current) == 2


def test_duplicate_inactive_markers_and_existing_obsolete_label(extractor, inputs):
    source, _, output = inputs
    marker = f'<{BASE}D1> <{BASE}vocab#active> "false"^^<http://www.w3.org/2001/XMLSchema#boolean> .\n'
    write_gzip(
        source,
        marker + marker + f'<{BASE}D1> <{RDFS.label}> "[OBSOLETE] Old"@en .\n',
    )
    assert extractor.extract_deleted(source, None, output) == 2
    graph = Graph().parse(output, format="nt")
    assert len(graph) == 2
    assert Literal("[OBSOLETE] Old", lang="en") in graph.objects()


def test_main_reports_failure(extractor, inputs, monkeypatch, capsys, caplog, tmp_path):
    source, report, output = inputs
    monkeypatch.setattr(
        "sys.argv",
        [
            "mtw",
            "tools",
            "--instance-dir",
            str(tmp_path / "instance"),
            "extract-deleted",
            str(source),
            str(report),
            "--out",
            str(output),
        ],
    )
    from mtw.cli import main

    assert main() == 1
    captured = capsys.readouterr()
    assert "extract-deleted failed" in caplog.text
    assert "Saved" not in captured.out
