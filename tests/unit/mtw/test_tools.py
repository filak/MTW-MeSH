"""Standalone commands must bypass all instance and service setup."""

import configparser
import gzip

import pytest

from mtw import cli

pytestmark = pytest.mark.usefixtures("fake_riot")


@pytest.mark.parametrize("override", [False, True])
def test_tools_without_instance(tmp_path, monkeypatch, override):
    monkeypatch.chdir(tmp_path)
    instance = tmp_path / "instance"
    data = tmp_path / "external-data" if override else instance / "_data"
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(instance))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    if override:
        monkeypatch.setenv("MTW_DATA_DIR", str(data))
    imports = data / "imports/rdf"
    imports.mkdir(parents=True)
    monkeypatch.setenv("MTW_CONFIG", str(tmp_path / "broken.ini"))
    (tmp_path / "broken.ini").write_text("invalid ini")
    (imports / "mesh_inactive.ttl").touch()
    assert cli.main(["tools", "get-inactive"]) == 0
    (imports / "source.txt").write_text(
        "D123456\tM123456\tFRE\tMH\tBonjour\tT123456\t\t\t2026-01-01\t\t\n",
        encoding="utf-8",
    )
    assert cli.main(["tools", "trx2nt", "source.txt", "fr", "http://example.org/"]) == 0
    converted = next(imports.glob("mesh-trx-fr_*.nt.gz"))
    assert cli.main(["tools", "nt2trx", str(converted)]) == 0
    with gzip.open(
        next(imports.glob("mtw-trx_*.nt.gz")), "rt", encoding="utf-8"
    ) as stream:
        assert "Bonjour" in stream.read()
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(converted),
                "http://example.org/",
                "urn:translated:",
                "new.nt.gz",
            ]
        )
        == 0
    )
    with gzip.open(imports / "source.nt.gz", "wt") as stream:
        stream.write(
            '<http://id.nlm.nih.gov/mesh/D123456> <http://www.w3.org/2000/01/rdf-schema#label> "label" .\n'
            "<http://id.nlm.nih.gov/mesh/M123456> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://id.nlm.nih.gov/mesh/vocab#Concept> .\n"
        )
    (imports / "report.txt").write_text(
        "Language\tDescriptorUI\tConceptUI\tString\nENG\tD123456\tM123456\tTerm\n"
    )
    assert cli.main(["tools", "extract-deleted", "source.nt.gz", "report.txt"]) == 0
    assert "D123456" in (imports / "mesh_inactive_backup.nt").read_text()
    assert cli.main(["tools", "extract-deleted", "mesh_inactive_backup.nt"]) == 1
    assert (
        cli.main(["tools", "extract-deleted", "source.nt.gz", "--out", "empty.nt"]) == 0
    )
    assert (imports / "empty.nt").read_bytes() == b""
    assert (imports / "new.nt.gz").is_file()
    assert not (instance / "conf").exists()
    assert (instance / "logs/mtw_cli.log").is_file()
    (imports / "unsupported.tsv").touch()
    assert cli.main(["tools", "trx2nt", "unsupported.tsv", "fr", "urn:test:"]) == 1


def test_admin_worker_only_keeps_login(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    args = ["instance", "set-admin"]
    assert cli.main([*args, "--login", "admin", "--pwd", "temporary-test-value"]) == 0
    config = configparser.ConfigParser(interpolation=None)
    path = tmp_path / "conf/mtw-admin.tmp"
    config.read(path)
    original = dict(config["adminconf"])
    key = config["worker"]["API_KEY"]
    assert cli.main([*args, "--worker"]) == 0
    config.read(path)
    assert original == dict(config["adminconf"])
    assert key != config["worker"]["API_KEY"]
