"""Offline checks for cursor-based inactive MeSH downloads."""

from unittest.mock import Mock

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.plugins.parsers.notation3 import BadSyntax
from rdflib.plugins.sparql import prepareQuery


@pytest.fixture
def downloader():
    from mtw import get_inactive

    return get_inactive


def graph(text):
    return Graph().parse(data=text, format="turtle")


def mock_download(monkeypatch, downloader, pages, graphs, totals):
    subjects = Mock(side_effect=pages)
    batches = Mock(side_effect=graphs)
    counts = Mock(side_effect=totals)
    monkeypatch.setattr(downloader, "fetch_inactive_subjects", subjects)
    monkeypatch.setattr(downloader, "fetch_rdf_batch", batches)
    monkeypatch.setattr(downloader, "count_matching_totals", counts)
    return subjects, batches, counts


@pytest.mark.parametrize("result_type", ["bytes", "text", "graph"])
def test_batch_uses_post_values_and_parses_turtle(downloader, monkeypatch, result_type):
    turtle = '<urn:s> <urn:p> "value"@en .'
    result = {"bytes": turtle.encode(), "text": turtle, "graph": graph(turtle)}[
        result_type
    ]
    client = Mock()
    client.query.return_value.convert.return_value = result
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
    fetched = downloader.fetch_rdf_batch("endpoint", [URIRef("urn:s")])
    assert list(fetched) == [
        (URIRef("urn:s"), URIRef("urn:p"), Literal("value", lang="en"))
    ]
    query = client.setQuery.call_args.args[0]
    assert "VALUES ?s { <urn:s> }" in query
    assert "meshv:active false" in query
    assert "ORDER BY" not in query and "OFFSET" not in query
    prepareQuery(query)
    client.setMethod.assert_called_once_with(downloader.POST)
    client.setReturnFormat.assert_called_once_with(downloader.TURTLE)
    client.setTimeout.assert_called_once_with(60)


def test_subject_query_orders_and_safely_serializes_cursor(downloader, monkeypatch):
    client = Mock()
    client.query.return_value.convert.return_value = {
        "results": {
            "bindings": [{"s": {"type": "uri", "value": "urn:z"}, "n": {"value": "2"}}]
        }
    }
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
    cursor = 'urn:a"\\tail'
    assert downloader.fetch_inactive_subjects("endpoint", cursor, 10) == [
        (URIRef("urn:z"), 2)
    ]
    query = client.setQuery.call_args.args[0]
    assert f"FILTER(STR(?s) > {Literal(cursor).n3()})" in query
    assert "GROUP BY ?s ORDER BY STR(?s) LIMIT 10" in query
    assert "OFFSET" not in query
    prepareQuery(query)
    client.setMethod.assert_called_once_with(downloader.POST)


def test_count_queries_resources_and_triples_and_propagates_failure(
    downloader, monkeypatch
):
    client = Mock()
    client.query.return_value.convert.return_value = {
        "results": {
            "bindings": [{"subjects": {"value": "2"}, "triples": {"value": "3"}}]
        }
    }
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
    assert downloader.count_matching_totals("endpoint") == (2, 3)
    prepareQuery(client.setQuery.call_args.args[0])
    client.query.side_effect = OSError("count unavailable")
    with pytest.raises(OSError, match="count unavailable"):
        downloader.count_matching_totals("endpoint")


def test_invalid_turtle_response_fails(downloader, monkeypatch):
    client = Mock()
    client.query.return_value.convert.return_value = b"invalid Turtle"
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
    with pytest.raises(BadSyntax):
        downloader.fetch_rdf_batch("endpoint", [URIRef("urn:a")])


def test_non_uri_resource_fails(downloader, monkeypatch):
    client = Mock()
    client.query.return_value.convert.return_value = {
        "results": {
            "bindings": [{"s": {"type": "bnode", "value": "a"}, "n": {"value": "1"}}]
        }
    }
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
    with pytest.raises(RuntimeError, match="no URI"):
        downloader.fetch_inactive_subjects("endpoint")


def test_download_uses_cursor_and_publishes_only_after_final_count(
    downloader, monkeypatch, tmp_path
):
    a, b = URIRef("urn:a"), URIRef("urn:b")
    output = tmp_path / "mesh_inactive.ttl"
    subjects, batches, counts = mock_download(
        monkeypatch,
        downloader,
        [[(a, 2)], [(b, 1)], []],
        [graph('<urn:a> <urn:p> "a"; <urn:q> "b" .'), graph('<urn:b> <urn:p> "c" .')],
        [(2, 3), (2, 3)],
    )

    def totals(endpoint):
        assert not output.exists()
        return (2, 3)

    counts.side_effect = totals
    downloader.retrieve_all_rdf("endpoint", output, limit=1, delay=0)
    assert [call.args[1] for call in subjects.call_args_list] == [None, str(a), str(b)]
    assert batches.call_count == 2 and counts.call_count == 2
    assert len(Graph().parse(output, format="turtle")) == 3
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize(
    "failure",
    [
        "overlap",
        "request",
        "parse",
        "initial_count",
        "final_count",
        "changed_total",
        "missing_subject",
    ],
)
def test_failure_never_publishes_output(downloader, monkeypatch, tmp_path, failure):
    a, b, c, d = (URIRef(f"urn:{letter}") for letter in "abcd")
    output = tmp_path / "mesh_inactive.ttl"
    pages = [[(a, 1), (b, 1)], [(c, 1), (d, 1)], []]
    graphs = [
        graph('<urn:a> <urn:p> "a" . <urn:b> <urn:p> "b" .'),
        graph('<urn:c> <urn:p> "c" . <urn:d> <urn:p> "d" .'),
    ]
    totals = [(4, 4), (4, 4)]
    if failure == "overlap":
        # The old downloader published this response because 2 + 2 == 4.
        graphs[1] = graph('<urn:b> <urn:p> "b" . <urn:d> <urn:p> "d" .')
    elif failure == "request":
        graphs[1] = OSError("connection lost")
    elif failure == "parse":
        graphs[1] = ValueError("invalid Turtle")
    elif failure == "initial_count":
        totals[0] = OSError("count unavailable")
    elif failure == "final_count":
        totals[1] = OSError("count unavailable")
    elif failure == "changed_total":
        totals[1] = (4, 5)
    elif failure == "missing_subject":
        pages[1] = []
    mock_download(monkeypatch, downloader, pages, graphs, totals)
    with pytest.raises((RuntimeError, ValueError, OSError)):
        downloader.retrieve_all_rdf("endpoint", output, delay=0)
    assert not output.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "page",
    [
        [(URIRef("urn:b"), 1), (URIRef("urn:a"), 1)],
        [(URIRef("urn:a"), 1), (URIRef("urn:a"), 1)],
        [(URIRef("urn:a"), 0)],
        [(URIRef("urn:a"), 9001)],
    ],
)
def test_invalid_resource_page_fails(downloader, monkeypatch, tmp_path, page):
    output = tmp_path / "mesh_inactive.ttl"
    mock_download(monkeypatch, downloader, [page], [], [(2, 2)])
    with pytest.raises(RuntimeError):
        downloader.retrieve_all_rdf("endpoint", output, delay=0)
    assert list(tmp_path.iterdir()) == []


def test_repeated_cursor_fails(downloader, monkeypatch, tmp_path):
    a = URIRef("urn:a")
    mock_download(
        monkeypatch,
        downloader,
        [[(a, 1)], [(a, 1)]],
        [graph('<urn:a> <urn:p> "a" .')],
        [(2, 2)],
    )
    with pytest.raises(RuntimeError, match="increasing"):
        downloader.retrieve_all_rdf("endpoint", tmp_path / "out.ttl", delay=0)
    assert list(tmp_path.iterdir()) == []


def test_batches_split_before_response_cap(downloader, monkeypatch, tmp_path):
    a, b = URIRef("urn:a"), URIRef("urn:b")
    graphs = [Graph(), Graph()]
    for index in range(5000):
        graphs[0].add((a, URIRef("urn:p"), Literal(index)))
        graphs[1].add((b, URIRef("urn:p"), Literal(index)))
    _, batches, _ = mock_download(
        monkeypatch,
        downloader,
        [[(a, 5000), (b, 5000)], []],
        graphs,
        [(2, 10000), (2, 10000)],
    )
    output = tmp_path / "out.ttl"
    downloader.retrieve_all_rdf("endpoint", output, delay=0)
    assert [call.args[1] for call in batches.call_args_list] == [[a], [b]]
    assert len(Graph().parse(output, format="turtle")) == 10000


def test_cursor_download_crosses_ten_thousand_resources(
    downloader, monkeypatch, tmp_path
):
    size = 10005
    rows = [(URIRef(f"urn:s:{index:05}"), 1) for index in range(size)]
    pages = [rows[start : start + 1000] for start in range(0, size, 1000)]
    graphs = []
    for page in pages:
        fetched = Graph()
        for subject, _ in page:
            fetched.add((subject, URIRef("urn:p"), Literal("value")))
        graphs.append(fetched)
    subjects, _, _ = mock_download(
        monkeypatch, downloader, pages + [[]], graphs, [(size, size), (size, size)]
    )
    output = tmp_path / "out.ttl"
    downloader.retrieve_all_rdf("endpoint", output, delay=0)
    assert subjects.call_count == 12
    assert len(Graph().parse(output, format="turtle")) == size


def test_interrupt_removes_temporary_file(downloader, monkeypatch, tmp_path):
    mock_download(
        monkeypatch,
        downloader,
        [[(URIRef("urn:a"), 1)]],
        [KeyboardInterrupt()],
        [(1, 1)],
    )
    with pytest.raises(KeyboardInterrupt):
        downloader.retrieve_all_rdf("endpoint", tmp_path / "out.ttl", delay=0)
    assert list(tmp_path.iterdir()) == []


def test_zero_results(downloader, monkeypatch, tmp_path):
    mock_download(monkeypatch, downloader, [[]], [], [(0, 0), (0, 0)])
    output = tmp_path / "out.ttl"
    downloader.retrieve_all_rdf("endpoint", output, delay=0)
    assert len(Graph().parse(output, format="turtle")) == 0


def test_existing_file_is_unchanged(downloader, monkeypatch, tmp_path):
    output = tmp_path / "mesh_inactive.ttl"
    output.write_bytes(b"existing data")
    count = Mock(side_effect=AssertionError("Unexpected request"))
    monkeypatch.setattr(downloader, "count_matching_totals", count)
    monkeypatch.setattr(
        "builtins.input", Mock(side_effect=AssertionError("Unexpected prompt"))
    )
    downloader.retrieve_all_rdf("endpoint", output)
    assert downloader.main(output) == 0
    assert output.read_bytes() == b"existing data"
    count.assert_not_called()


def test_main_reports_count_failure(downloader, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr(
        downloader,
        "count_matching_totals",
        Mock(side_effect=OSError("count unavailable")),
    )
    output = tmp_path / "imports" / "mesh_inactive.ttl"
    assert downloader.main(output) == 1
    captured = capsys.readouterr()
    assert "Download failed: count unavailable" in captured.err
    assert "Output:" not in captured.out
    assert not output.exists()
