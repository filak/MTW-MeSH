"""CLI stages are sent to both the console and the operational log."""

import io
import logging
from unittest.mock import Mock

import pytest
from rdflib import Graph

from mtw import cli, get_inactive


@pytest.fixture
def console_log(monkeypatch):
    stream = io.StringIO()
    configure = cli.configure_cli_log

    def setup(instance):
        configure(instance)
        handler = logging.StreamHandler(stream)
        logging.getLogger("mtw").addHandler(handler)

    monkeypatch.setattr(cli, "configure_cli_log", setup)
    yield stream
    logger = logging.getLogger("mtw")
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()


def test_tool_stages_reach_console_and_file(
    tmp_path, monkeypatch, fake_riot, console_log
):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    monkeypatch.setenv("MTW_CONFIG", str(tmp_path / "broken.ini"))
    (tmp_path / "broken.ini").write_text("invalid INI", encoding="utf-8")
    source = tmp_path / "source.ttl"
    source.write_text(
        '<http://old.test/s> <http://old.test/p> "value" .', encoding="utf-8"
    )
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(source),
                "http://old.test/",
                "http://new.test/",
                str(tmp_path / "out.nt.gz"),
            ]
        )
        == 0
    )
    file_log = (tmp_path / "logs/mtw_cli.log").read_text(encoding="utf-8")
    for output in (console_log.getvalue(), file_log):
        assert "Converting RDF to N-Triples" in output
        assert "Replacing RDF namespaces" in output
        assert "completed" in output
        assert "elapsed" in output
    assert not (tmp_path / "conf").exists()


def test_download_reports_pages_to_console_and_file(tmp_path, monkeypatch, console_log):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    count_client = Mock()
    count_client.query.return_value.convert.return_value = {
        "results": {
            "bindings": [{"subjects": {"value": "1"}, "triples": {"value": "1"}}]
        }
    }
    monkeypatch.setattr(get_inactive, "SPARQLWrapper", lambda _: count_client)
    subject = get_inactive.URIRef("http://example.test/s")
    resources = [[(subject, 1)], []]
    monkeypatch.setattr(
        get_inactive, "fetch_inactive_subjects", lambda *args: resources.pop(0)
    )
    pages = [
        Graph().parse(
            data='<http://example.test/s> <http://example.test/p> "value" .',
            format="nt",
        ),
    ]
    monkeypatch.setattr(get_inactive, "fetch_rdf_batch", lambda *args: pages.pop(0))
    monkeypatch.setattr(get_inactive.time, "sleep", lambda _: None)
    assert cli.main(["tools", "get-inactive"]) == 0
    file_log = (tmp_path / "logs/mtw_cli.log").read_text(encoding="utf-8")
    for output in (console_log.getvalue(), file_log):
        assert "Downloading inactive RDF" in output
        assert "resource page: after=None, limit=1000" in output
        assert "Downloaded 1 triples" in output
        assert "Counting inactive RDF resources and triples completed" in output
        assert "completed" in output
