"""CLI stages are sent to both the console and the operational log."""

import io
import logging
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from rdflib import Graph
from tqdm import tqdm

from mtw import cli, extract_deleted, get_inactive


@pytest.mark.parametrize("tool", ["extract", "download"])
@pytest.mark.parametrize("terminal", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_tool_bars_redirect_logs_and_restore_handlers(
    tmp_path, monkeypatch, tool, terminal, fail
):
    class Console(io.StringIO):
        def isatty(self):
            return terminal

    stream = Console()
    monkeypatch.setattr("sys.stderr", stream)
    root = logging.getLogger()
    console = logging.StreamHandler(stream)
    monkeypatch.setattr(root, "handlers", [console])
    monkeypatch.setattr(root, "level", logging.INFO)
    logger = logging.getLogger("mtw")
    file_handler = logging.FileHandler(tmp_path / "operation.log", encoding="utf-8")
    monkeypatch.setattr(logger, "handlers", [file_handler])
    monkeypatch.setattr(logger, "level", logging.INFO)
    monkeypatch.setattr(logger, "propagate", True)
    write = Mock(wraps=tqdm.write)
    monkeypatch.setattr(tqdm, "write", write)

    def report():
        logger.info("Activity during the bar")
        if fail:
            raise RuntimeError("Stopped during progress")

    source = tmp_path / "input.nt"
    source.write_text(
        '<http://id.nlm.nih.gov/mesh/D1> <http://www.w3.org/2000/01/rdf-schema#label> "value" .\n',
        encoding="utf-8",
    )
    if tool == "extract":

        def graph():
            report()
            return Graph()

        monkeypatch.setattr(extract_deleted, "Graph", graph)

        def run():
            list(extract_deleted._scan_rdf(source))

    else:
        subject = get_inactive.URIRef("http://id.nlm.nih.gov/mesh/D1")
        pages = [[(subject, 1)], []]

        def subjects(*args):
            report()
            return pages.pop(0)

        monkeypatch.setattr(get_inactive, "fetch_inactive_subjects", subjects)
        monkeypatch.setattr(get_inactive, "count_matching_totals", lambda _: (1, 1))
        monkeypatch.setattr(
            get_inactive,
            "fetch_rdf_batch",
            lambda *args: Graph().parse(source, format="nt"),
        )

        def run():
            get_inactive.retrieve_all_rdf("endpoint", tmp_path / "out.ttl", delay=0)

    try:
        with (
            pytest.raises(RuntimeError, match="Stopped during progress")
            if fail
            else nullcontext()
        ):
            run()
        assert any(
            call.args[0] == "Activity during the bar" for call in write.call_args_list
        )
        assert ("\r" in stream.getvalue()) == terminal
        assert root.handlers == [console]
        assert logger.handlers == [file_handler]
        assert "Activity during the bar" in (tmp_path / "operation.log").read_text(
            encoding="utf-8"
        )
    finally:
        file_handler.close()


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
