"""Small RDF fixtures emulate RIOT at its process boundary without Java."""

from contextlib import contextmanager
import gzip
import io
from pathlib import Path

import pytest
from rdflib import Dataset, Graph


@pytest.fixture
def isolated_tool_log(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path / "log-instance"))


@pytest.fixture
def fake_riot(monkeypatch):
    from mtw.rdf_io import Riot, rdf_syntax

    calls = []

    @contextmanager
    def launch(command, **kwargs):
        calls.append(command)
        source = Path(command[-1])
        syntax = rdf_syntax(source)
        model = Dataset() if syntax == ".nq" else Graph()
        opener = gzip.open if source.name.lower().endswith(".gz") else open
        try:
            with opener(source, "rb") as stream:
                model.parse(
                    stream,
                    publicID=next(
                        (
                            arg.removeprefix("--base=")
                            for arg in command
                            if arg.startswith("--base=")
                        ),
                        source.as_uri(),
                    ),
                    format={".nt": "nt", ".ttl": "turtle", ".nq": "nquads"}[syntax],
                )
        except Exception as error:
            raise ValueError("Invalid RDF") from error
        output_format = "nquads" if "--output=NQ" in command else "nt"

        class Process:
            stdout = io.BytesIO(model.serialize(format=output_format).encode("utf-8"))
            returncode = 0

            def wait(self):
                return 0

        yield Process()

    monkeypatch.setattr(
        Riot, "_child", lambda self, command, **kwargs: launch(command, **kwargs)
    )
    return calls


@pytest.fixture
def fake_rdf_riot(fake_riot, monkeypatch):
    from mtw.rdf import RdfManager
    from mtw.rdf_io import Riot

    original = RdfManager._child

    def launch(self, command, **kwargs):
        if command[0] == "riot":
            return Riot.from_options()._child(command, **kwargs)
        return original(self, command, **kwargs)

    monkeypatch.setattr(RdfManager, "_child", launch)
    return fake_riot
