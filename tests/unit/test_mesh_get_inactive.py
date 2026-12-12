"""Offline checks for complete and failed inactive MeSH downloads."""

import importlib.util
from pathlib import Path
import re
from unittest.mock import Mock

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.plugins.sparql import prepareQuery


@pytest.fixture
def downloader():
    path = (
        Path(__file__).resolve().parents[2] / "src" / "tools" / "mesh-get-inactive.py"
    )
    spec = importlib.util.spec_from_file_location("mesh_get_inactive", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("result_type", ["bytes", "text", "graph"])
def test_fetch_parses_turtle_and_accepts_graph(downloader, monkeypatch, result_type):
    turtle = '<urn:s> <urn:p> "value"@en .'
    result = {
        "bytes": turtle.encode(),
        "text": turtle,
        "graph": Graph().parse(data=turtle, format="turtle"),
    }[result_type]
    client = Mock()
    client.query.return_value.convert.return_value = result
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))

    graph = downloader.fetch_rdf_page(
        "https://example.invalid/sparql",
        downloader.INACTIVE_QUERY,
        limit=10,
        offset=10000,
    )

    assert list(graph) == [
        (URIRef("urn:s"), URIRef("urn:p"), Literal("value", lang="en"))
    ]
    query = client.setQuery.call_args.args[0]
    assert query.endswith("LIMIT 10 OFFSET 10000")
    assert "CONSTRUCT" in query
    assert "ORDER BY" not in query
    prepareQuery(query)
    client.setReturnFormat.assert_called_once_with(downloader.TURTLE)
    client.addParameter.assert_not_called()
    client.setTimeout.assert_called_once_with(60)


def test_download_publishes_only_after_empty_graph(downloader, monkeypatch, tmp_path):
    output = tmp_path / "mesh_inactive.ttl"
    offsets = []
    pages = [
        Graph().parse(data='<urn:a> <urn:p> "a"; <urn:q> "b" .', format="turtle"),
        Graph().parse(data='<urn:b> <urn:p> "c" .', format="turtle"),
        Graph().parse(data="@prefix ex: <urn:> .", format="turtle"),
    ]

    def fetch(endpoint, query, limit, offset):
        assert not output.exists()
        offsets.append(offset)
        return pages.pop(0)

    monkeypatch.setattr(downloader, "fetch_rdf_page", fetch)
    downloader.retrieve_all_rdf(
        "endpoint", downloader.INACTIVE_QUERY, output, 3, limit=2, delay=0
    )

    assert offsets == [0, 2, 4]
    assert len(Graph().parse(output, format="turtle")) == 3
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("failure", ["request", "count", "parse"])
def test_failure_removes_temporary_output(downloader, monkeypatch, tmp_path, failure):
    output = tmp_path / "mesh_inactive.ttl"
    graph = Graph().parse(data='<urn:s> <urn:p> "value" .', format="turtle")
    if failure == "request":
        fetch = Mock(side_effect=[graph, OSError("connection lost")])
    elif failure == "count":
        fetch = Mock(side_effect=[graph, Graph()])
    else:
        client = Mock()
        client.query.return_value.convert.return_value = b"invalid Turtle"
        monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))
        fetch = downloader.fetch_rdf_page
    monkeypatch.setattr(downloader, "fetch_rdf_page", fetch)

    with pytest.raises(Exception):
        downloader.retrieve_all_rdf(
            "endpoint", downloader.INACTIVE_QUERY, output, 2, delay=0
        )

    assert not output.exists()
    assert list(tmp_path.iterdir()) == []


def test_existing_file_is_unchanged(downloader, monkeypatch, tmp_path):
    output = tmp_path / "mesh_inactive.ttl"
    output.write_bytes(b"existing data")
    fetch = Mock(side_effect=AssertionError("Unexpected request"))
    monkeypatch.setattr(downloader, "fetch_rdf_page", fetch)

    downloader.retrieve_all_rdf("endpoint", downloader.INACTIVE_QUERY, output)

    assert output.read_bytes() == b"existing data"
    fetch.assert_not_called()


def test_unknown_count_and_zero_results(downloader, monkeypatch, tmp_path):
    output = tmp_path / "mesh_inactive.ttl"
    monkeypatch.setattr(downloader, "fetch_rdf_page", Mock(return_value=Graph()))

    downloader.retrieve_all_rdf("endpoint", downloader.INACTIVE_QUERY, output, delay=0)

    assert len(Graph().parse(output, format="turtle")) == 0


def test_main_skips_existing_file_without_prompt(downloader, monkeypatch, tmp_path):
    monkeypatch.setattr(downloader, "__file__", str(tmp_path / "downloader.py"))
    (tmp_path / "mesh_inactive.ttl").write_text("existing data", encoding="utf-8")
    prompt = Mock(side_effect=AssertionError("Unexpected prompt"))
    count = Mock(side_effect=AssertionError("Unexpected request"))
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(downloader, "count_matching_triples", count)

    assert downloader.main() == 0
    prompt.assert_not_called()
    count.assert_not_called()


def test_main_reports_failure_and_uses_original_query(
    downloader, monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(downloader, "__file__", str(tmp_path / "downloader.py"))
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr(downloader, "count_matching_triples", lambda _: 10)
    retrieve = Mock(side_effect=RuntimeError("incomplete"))
    monkeypatch.setattr(downloader, "retrieve_all_rdf", retrieve)

    assert downloader.main() == 1
    query = retrieve.call_args.args[1]
    prepareQuery(query + "\nLIMIT 1000 OFFSET 0")
    assert "CONSTRUCT" in query
    assert "ORDER BY" not in query
    captured = capsys.readouterr()
    assert "Download failed: incomplete" in captured.err
    assert "Output:" not in captured.out


def test_download_crosses_ten_thousand_boundary(downloader, monkeypatch, tmp_path):
    """Model NLM truncation of ordered queries, while unordered queries continue."""
    output = tmp_path / "mesh_inactive.ttl"
    client = Mock()
    offsets = []

    def response():
        query = client.setQuery.call_args.args[0]
        match = re.search(r"LIMIT (\d+) OFFSET (\d+)$", query)
        limit, offset = map(int, match.groups())
        offsets.append(offset)
        end = min(offset + limit, 10005)
        if "ORDER BY" in query:
            end = min(end, 10000)
        graph = Graph()
        for i in range(offset, end):
            graph.add((URIRef(f"urn:s:{i}"), URIRef("urn:p"), Literal("value")))
        return graph

    client.query.return_value.convert.side_effect = response
    monkeypatch.setattr(downloader, "SPARQLWrapper", Mock(return_value=client))

    downloader.retrieve_all_rdf(
        "endpoint", downloader.INACTIVE_QUERY, output, 10005, limit=1000, delay=0
    )

    graph = Graph().parse(output, format="nt")
    assert len(graph) == 10005
    assert (URIRef("urn:s:10004"), URIRef("urn:p"), Literal("value")) in graph
    assert offsets == list(range(0, 12000, 1000))
