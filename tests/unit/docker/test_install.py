"""Compatibility adapters contain dispatch only; services are tested in unit/mtw."""

from pathlib import Path
import runpy
import sys

import pytest
from mtw import cli


@pytest.mark.parametrize(
    "script,arguments,expected",
    [
        ("manage.py", ["clean", "--year", "2027"], ["rdf", "clean", "--year", "2027"]),
        (
            "manage.py",
            ["backup", "--name", "snapshot"],
            ["backup", "--name", "snapshot"],
        ),
        ("install.py", ["web"], ["app"]),
        ("install.py", ["web-health"], ["app-health"]),
        (
            "install.py",
            ["restore-sqlite", "--database", "legacy.bak"],
            ["instance", "restore-sqlite", "--database", "legacy.bak"],
        ),
    ],
)
def test_legacy_script_dispatch(script, arguments, expected, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "main", lambda argv: calls.append(argv) or 0)
    monkeypatch.setattr(sys, "argv", [script, *arguments])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(
            str(Path(__file__).resolve().parents[3] / "docker" / script),
            run_name="__main__",
        )
    assert result.value.code == 0
    assert calls == [expected]
