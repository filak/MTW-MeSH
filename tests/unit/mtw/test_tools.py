"""Standalone commands must bypass all instance and service setup."""

import configparser
import gzip

from mtw import cli


def test_tools_without_instance(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MTW_CONFIG", str(tmp_path / "broken.ini"))
    (tmp_path / "broken.ini").write_text("invalid ini")
    (tmp_path / "mesh_inactive.ttl").touch()
    assert cli.main(["tools", "get-inactive"]) == 0
    (tmp_path / "source.txt").write_text(
        "D123456\tM123456\tFRE\tMH\tBonjour\tT123456\t\t\t2026-01-01\t\t\n",
        encoding="utf-8",
    )
    assert cli.main(["tools", "trx2nt", "source.txt", "fr", "http://example.org/"]) == 0
    converted = next(tmp_path.glob("mesh-trx-fr_*.nt.gz"))
    assert cli.main(["tools", "nt2trx", str(converted)]) == 0
    with gzip.open(
        next(tmp_path.glob("mtw-trx_*.nt.gz")), "rt", encoding="utf-8"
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
    with gzip.open("source.nt.gz", "wt") as stream:
        stream.write('<http://id.nlm.nih.gov/mesh/D123456> <urn:p> "label" .\n')
    (tmp_path / "report.txt").write_text(
        "Language\tDescriptorUI\tConceptUI\tString\nENG\tD123456\tM123456\tTerm\n"
    )
    assert cli.main(["tools", "extract-deleted", "source.nt.gz", "report.txt"]) == 0
    assert "D123456" in (tmp_path / "mesh_inactive_new.nt").read_text()
    assert not (tmp_path / "instance").exists()
    (tmp_path / "unsupported.tsv").touch()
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
