"""CLI, standalone tools, and runtime consumers share the instance data root."""

from pathlib import Path
import gzip

from flask import Flask
import pytest

from mtw import cli
from mtw.config import defaults_directory, rdf_arguments, resolve
from mtw.instance import InstanceManager
from shared.term_lookup import TermLookup
from shared.utils import get_instance_dir

pytestmark = pytest.mark.usefixtures("fake_riot")


def arguments(*values):
    common, command = cli.parser()
    options, remaining = common.parse_known_args(values)
    return command.parse_args(remaining, namespace=options)


@pytest.mark.parametrize("override", [False, True])
def test_data_root_is_shared(tmp_path, monkeypatch, override):
    instance = tmp_path / "instance"
    data = tmp_path / "external-data" if override else instance / "_data"
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(instance))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    if override:
        monkeypatch.setenv("MTW_DATA_DIR", str(data))
    args = arguments("instance", "prepare")
    settings = resolve(args)
    assert settings.backup_dir == data / "backups"
    InstanceManager(settings).prepare()
    for directory in ("out", "lookups", "imports/rdf", "imports/db", "backups/sets"):
        assert (data / directory).is_dir()
    assert (data / "out/structure.json").is_file()
    assert TermLookup(instance, {}).directory == data / "lookups"
    app = Flask(__name__, instance_path=str(instance))
    app.config["MTW_INSTANCE_DIR"] = str(instance)
    assert Path(get_instance_dir(app, "_data/out")) == data / "out"
    assert Path(get_instance_dir(app, "conf/mesh.ttl")) == instance / "conf/mesh.ttl"
    args = arguments("rdf", "update", "--mesh", "mesh.nt", "--translations", "trx.nt")
    settings = resolve(args)
    rdf_arguments(settings, args)
    assert args.mesh == data / "imports/rdf/mesh.nt"
    assert args.translations == data / "imports/rdf/trx.nt"
    assert settings.data_dir == settings.fuseki_base / "databases/mesh"
    if override:
        assert not (instance / "_data").exists()


def test_instance_cli_path_precedes_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path / "ignored"))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    instance = tmp_path / "selected"
    settings = resolve(
        arguments("instance", "prepare", "--instance-dir", str(instance))
    )
    assert settings.backup_dir == instance / "_data/backups"


def test_backup_override_precedes_data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MTW_BACKUP_DIR", str(tmp_path / "backups"))
    settings = resolve(arguments("instance", "prepare"))
    assert settings.backup_dir == tmp_path / "backups"
    settings = resolve(arguments("instance", "prepare", "--backup-dir", str(tmp_path)))
    assert settings.backup_dir == tmp_path


@pytest.mark.parametrize("value", ["", "relative-data"])
def test_empty_and_relative_data_paths(tmp_path, monkeypatch, value):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MTW_DATA_DIR", value)
    monkeypatch.setenv("MTW_INSTANCE_DIR", "selected")
    settings = resolve(arguments("instance", "prepare"))
    expected = tmp_path / (value or "selected/_data")
    assert settings.backup_dir == expected / "backups"


def test_tools_use_explicit_instance_without_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path / "ignored"))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    instance = tmp_path / "selected"
    output = instance / "_data/imports/rdf/mesh_inactive.ttl"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"reviewed output")
    assert cli.main(["tools", "get-inactive", "--instance-dir", str(instance)]) == 0
    assert output.read_bytes() == b"reviewed output"
    assert not (tmp_path / "ignored").exists()


def test_data_override_does_not_select_triplestore(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    (instance / "conf").mkdir(parents=True)
    (instance / "conf/mesh.ttl").write_bytes(
        (defaults_directory() / "conf/mesh.ttl").read_bytes()
    )
    monkeypatch.setenv("MTW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FUSEKI_BASE", str(tmp_path / "rdf"))
    settings = resolve(arguments("rdf", "serve", "--instance-dir", str(instance)))
    assert settings.data_dir == tmp_path / "rdf/databases/mesh"


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("absolute", [False, True])
def test_tools_resolve_paths_from_data(tmp_path, monkeypatch, override, absolute):
    monkeypatch.chdir(tmp_path)
    instance = tmp_path / "instance"
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(instance))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    data = tmp_path / "external-data" if override else instance / "_data"
    if override:
        monkeypatch.setenv("MTW_DATA_DIR", str(data))
    base = tmp_path if absolute else data
    source = base / "staging/source.nt"
    source.parent.mkdir(parents=True)
    source.write_text('<urn:old:s> <urn:p> "value" .\n', encoding="utf-8")
    output = base / "staging/changed.nt.gz"
    assert (
        cli.main(
            [
                "tools",
                "update-ns",
                str(source) if absolute else "./staging/source.nt",
                "urn:old:",
                "urn:new:",
                str(output) if absolute else "./staging/changed.nt.gz",
            ]
        )
        == 0
    )
    with gzip.open(output, "rt", encoding="utf-8") as stream:
        assert stream.read() == '<urn:new:s> <urn:p> "value" .\n'
    if absolute:
        assert not data.exists()
    else:
        assert not (tmp_path / "staging").exists()


@pytest.mark.parametrize("override", [False, True])
def test_extract_deleted_uses_data_backups_and_downloads(
    tmp_path, monkeypatch, override
):
    monkeypatch.chdir(tmp_path)
    instance = tmp_path / "instance"
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(instance))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    data = tmp_path / "external-data" if override else instance / "_data"
    if override:
        monkeypatch.setenv("MTW_DATA_DIR", str(data))
    backup = data / "backups/2026/mesh_bkp.nt.gz"
    backup.parent.mkdir(parents=True)
    with gzip.open(backup, "wt", encoding="utf-8") as stream:
        stream.write(
            '<http://id.nlm.nih.gov/mesh/D123456> <http://www.w3.org/2000/01/rdf-schema#label> "label" .\n'
            "<http://id.nlm.nih.gov/mesh/M123456> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://id.nlm.nih.gov/mesh/vocab#Concept> .\n"
        )
    report = data / "downloads/deleted_mh.txt"
    report.parent.mkdir()
    report.write_text(
        "Language\tDescriptorUI\tConceptUI\tString\nENG\tD123456\tM123456\tTerm\n",
        encoding="utf-8",
    )
    assert (
        cli.main(
            [
                "tools",
                "extract-deleted",
                "backups/2026/mesh_bkp.nt.gz",
                "downloads/deleted_mh.txt",
                "--out",
                "imports/rdf/2026/deleted.nt",
            ]
        )
        == 0
    )
    output = data / "imports/rdf/2026/deleted.nt"
    assert "D123456" in output.read_text(encoding="utf-8")
    assert not (tmp_path / "imports").exists()


def test_update_resolves_optional_deletion_report(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf/mesh.ttl").write_bytes(
        (defaults_directory() / "conf/mesh.ttl").read_bytes()
    )
    args = arguments(
        "rdf",
        "update",
        "--mesh",
        "mesh_complete.ttl.gz",
        "--backup",
        "backup.nq.gz",
        "--deleted",
        "deleted_mh.txt",
    )
    rdf_arguments(resolve(args), args)
    assert args.deleted == tmp_path / "_data/imports/rdf/deleted_mh.txt"


@pytest.mark.parametrize("filename", ["inactive.nt.gz", "imports/inactive.nt.gz"])
def test_update_resolves_inactive_input(tmp_path, monkeypatch, filename):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    monkeypatch.delenv("MTW_DATA_DIR", raising=False)
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf/mesh.ttl").write_bytes(
        (defaults_directory() / "conf/mesh.ttl").read_bytes()
    )
    args = arguments(
        "rdf",
        "update",
        "--mesh",
        "mesh.nt.gz",
        "--translations",
        "trx.nt.gz",
        "--inactive",
        filename,
    )
    rdf_arguments(resolve(args), args)
    expected = (
        tmp_path / "_data/imports/rdf" / filename
        if filename == "inactive.nt.gz"
        else tmp_path / "_data" / filename
    )
    assert args.inactive == expected
