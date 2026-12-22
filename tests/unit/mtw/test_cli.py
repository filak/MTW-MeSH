"""Installed CLI behavior and offline integrity without external services."""

from contextlib import closing
import errno
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
from urllib.error import HTTPError, URLError

import pytest

from mtw import cli
from mtw.config import defaults_directory, rdf_arguments, resolve
from mtw.instance import InstanceManager
from mtw.locking import exclusive, maintenance
from mtw.process import child, java_command
from mtw.rdf import RdfManager
from application.modules.database_migrations import latest_revision


def copy_assembler(instance):
    target = instance / "conf/mesh.ttl"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((defaults_directory() / "conf/mesh.ttl").read_bytes())


@pytest.fixture(autouse=True)
def isolated_rdf_paths(tmp_path, monkeypatch):
    from shared.term_lookup import TermLookup

    monkeypatch.setattr(
        RdfManager,
        "translation_lookup",
        lambda self: TermLookup(
            self.settings.instance_dir,
            {"TARGET_LANG": "cs", "TARGET_NS": "http://example.test/mesh/"},
        ),
    )
    monkeypatch.setattr(RdfManager, "rebuild_term_lookup", lambda *args, **kwargs: None)
    monkeypatch.setenv("FUSEKI_BASE", str(tmp_path / "runtime"))
    copy_assembler(tmp_path)

    def stopped_fuseki(*args, **kwargs):
        raise URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused"))

    monkeypatch.setattr(cli, "urlopen", stopped_fuseki)


def settings_for(tmp_path, *arguments):
    common, parser = cli.parser()
    options, rest = common.parse_known_args(
        ["--instance-dir", str(tmp_path), *arguments]
    )
    args = parser.parse_args(rest, namespace=options)
    if args.command in {"rdf", "backup"}:
        copy_assembler(tmp_path)
    return resolve(args), args


def test_default_assembler_uses_selected_instance_not_config_directory(tmp_path):
    config = tmp_path / "settings.ini"
    config.write_text("[management]\n", encoding="utf-8")
    instance = tmp_path / "selected-instance"
    settings, _ = settings_for(
        instance, "--config", str(config), "instance", "validate"
    )
    assert settings.assembler == instance / "conf/mesh.ttl"
    assert not instance.exists()


@pytest.mark.parametrize(
    "option,environment,field",
    [
        ("JENA_HOME", "JENA_HOME", "jena_home"),
        ("FUSEKI_HOME", "FUSEKI_HOME", "fuseki_home"),
        ("FUSEKI_BASE", "FUSEKI_BASE", "fuseki_base"),
    ],
)
def test_standard_jena_paths_follow_configuration_precedence(
    tmp_path, monkeypatch, option, environment, field
):
    write_ini(tmp_path, f"[management]\n{option}=../from-ini\n")
    monkeypatch.delenv(environment, raising=False)
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert getattr(selected, field) == tmp_path / "from-ini"
    monkeypatch.setenv(environment, str(tmp_path / "from-environment"))
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert getattr(selected, field) == tmp_path / "from-environment"
    selected, _ = settings_for(
        tmp_path, "rdf", "serve", "--set", f"management.{option}=../from-set"
    )
    assert getattr(selected, field) == tmp_path / "from-set"
    selected, _ = settings_for(
        tmp_path,
        "rdf",
        "serve",
        "--set",
        f"management.{option}=../from-set",
        "--" + option.lower().replace("_", "-"),
        str(tmp_path / "from-cli"),
    )
    assert getattr(selected, field) == tmp_path / "from-cli"
    assert selected.value(option) == "../from-set"


def test_java_selection_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("MTW_JAVA", raising=False)
    monkeypatch.delenv("JAVA_HOME", raising=False)
    write_ini(tmp_path, "[management]\nJAVA=\n")
    selected, _ = settings_for(tmp_path, "instance", "validate")
    assert selected.java == "java"

    # A missing executable must remain selected instead of falling back to PATH.
    java_home = tmp_path / "Missing Java Home"
    monkeypatch.setenv("JAVA_HOME", str(java_home))
    executable = "java.exe" if os.name == "nt" else "java"
    selected, _ = settings_for(tmp_path, "instance", "validate")
    assert selected.java == str(java_home / "bin" / executable)

    ini_java = tmp_path / "INI Java" / executable
    write_ini(tmp_path, f"[management]\nJAVA={ini_java}\n")
    selected, _ = settings_for(tmp_path, "instance", "validate")
    assert selected.java == str(ini_java)

    environment_java = tmp_path / "MTW Java" / executable
    monkeypatch.setenv("MTW_JAVA", str(environment_java))
    selected, _ = settings_for(tmp_path, "instance", "validate")
    assert selected.java == str(environment_java)

    cli_java = tmp_path / "CLI Java" / executable
    selected, _ = settings_for(
        tmp_path, "instance", "validate", "--java", str(cli_java)
    )
    assert selected.java == str(cli_java)


@pytest.mark.parametrize("tool", ["riot", "java"])
def test_java_options_configuration_and_command_line(tmp_path, tool):
    (tmp_path / "jena/lib").mkdir(parents=True)
    write_ini(
        tmp_path,
        "[management]\nJAVA_OPTIONS=--add-modules=jdk.incubator.vector "
        '-Xmx4g "-Dexample.path=C:/Program Files/example"\n',
    )
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    selected.jena_home = tmp_path / "jena"
    assert selected.java_options == (
        "--add-modules=jdk.incubator.vector",
        "-Xmx4g",
        "-Dexample.path=C:/Program Files/example",
    )
    command = RdfManager(selected).command([tool, "--help"])
    assert command[1:4] == list(selected.java_options)
    assert command[-1] == "--help"

    selected, _ = settings_for(
        tmp_path, "rdf", "serve", "--java-options=-Xmx2g -Dliteral=$HOME"
    )
    assert selected.java_options == ("-Xmx2g", "-Dliteral=$HOME")
    selected, _ = settings_for(tmp_path, "rdf", "serve", "--java-options=")
    assert selected.java_options == ()


def test_java_options_absent_or_empty(tmp_path):
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert selected.java_options == ()
    write_ini(tmp_path, "[management]\nJAVA_OPTIONS=\n")
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert selected.java_options == ()


def test_java_options_reject_unmatched_quotes_before_dispatch(tmp_path):
    with pytest.raises(ValueError, match="Invalid JAVA_OPTIONS/--java-options"):
        settings_for(tmp_path, "rdf", "serve", '--java-options="unfinished')
    assert not (tmp_path / "runtime/databases/mesh").exists()


def test_obsolete_jena_environment_variables_are_not_used(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JENA_HOME", raising=False)
    monkeypatch.delenv("FUSEKI_BASE", raising=False)
    monkeypatch.delenv("FUSEKI_HOME", raising=False)
    for name in ("MTW_JENA_HOME", "JENAROOT"):
        monkeypatch.setenv(name, str(tmp_path / "obsolete"))
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert selected.jena_home == tmp_path / "jena"
    assert selected.fuseki_home == tmp_path / "fuseki"
    assert RdfManager(selected).JAR == tmp_path / "fuseki/fuseki-server.jar"
    assert selected.fuseki_base == tmp_path


def test_fuseki_home_locates_jar(tmp_path, monkeypatch):
    monkeypatch.setenv("FUSEKI_HOME", str(tmp_path / "fuseki-distribution"))
    selected, _ = settings_for(tmp_path, "rdf", "serve")
    assert (
        RdfManager(selected).JAR == tmp_path / "fuseki-distribution/fuseki-server.jar"
    )


def write_ini(root, text=""):
    path = root / "conf/mtw.ini"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        text
        or "[appconf]\nTARGET_YEAR=2027\nPREV_YEAR_DEF=2026\nPREV_YEARS=2026\nCREATED_AFTER=2027-01-01\nREVISED_AFTER=2027-01-01\n[sparqlconf]\nSOURCE_NS=http://id.nlm.nih.gov/mesh/\nTARGET_LANG=cs\nTARGET_NS=http://example.test/\n[flowconf]\nROLES=viewer\nDESC_NOTES=annotation\nTRX_NOTES=annotation\n",
        encoding="utf-8",
    )
    return path


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE retained (id INTEGER, value TEXT)")
        connection.execute(
            "INSERT INTO retained VALUES (73, 'original hash and snapshot')"
        )
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute(
            "INSERT INTO alembic_version VALUES (?)", (latest_revision(),)
        )


def test_precedence_and_literal_values(tmp_path, monkeypatch):
    write_ini(tmp_path, "[management]\nBACKUP_DIR=../stored\n[appconf]\nCUSTOM=100%\n")
    settings, _ = settings_for(tmp_path, "instance", "validate")
    assert settings.backup_dir == tmp_path / "stored"
    assert settings.config["appconf"]["CUSTOM"] == "100%"
    monkeypatch.setenv("MTW_BACKUP_DIR", str(tmp_path / "environment"))
    settings, _ = settings_for(
        tmp_path, "instance", "validate", "--backup-dir", str(tmp_path / "argument")
    )
    assert settings.backup_dir == tmp_path / "argument"
    monkeypatch.setenv("MTW_DATABASE_TYPE", "sqlite")
    settings, _ = settings_for(
        tmp_path, "instance", "validate", "--set", "appconf.DATABASE_TYPE=postgres"
    )
    assert settings.config["appconf"]["DATABASE_TYPE"] == "postgres"


@pytest.mark.parametrize("filename", ["mesh.nt", "inputs/mesh.nt"])
def test_legacy_rdf_settings_and_argument_precedence(tmp_path, monkeypatch, filename):
    write_ini(
        tmp_path,
        f"[appconf]\nTARGET_YEAR=2027\n[docker]\nMESH_FILE={filename}\n",
    )
    monkeypatch.setenv("MTW_TARGET_YEAR", "2026")
    settings, args = settings_for(tmp_path, "rdf", "clean", "--target-year", "2028")
    rdf_arguments(settings, args)
    assert args.year == 2028
    assert args.mesh == tmp_path / "conf" / filename
    settings.config["rdf"] = {"MESH_FILE": "different"}
    with pytest.raises(ValueError, match="Conflicting"):
        rdf_arguments(settings, args)


@pytest.mark.parametrize("environment_year,expected", [(None, 2027), ("2026", 2026)])
def test_target_year_environment_and_ini_fallback(
    tmp_path, monkeypatch, environment_year, expected
):
    write_ini(tmp_path, "[appconf]\nTARGET_YEAR=2027\n")
    monkeypatch.delenv("MTW_TARGET_YEAR", raising=False)
    if environment_year is not None:
        monkeypatch.setenv("MTW_TARGET_YEAR", environment_year)
    settings, args = settings_for(tmp_path, "rdf", "clean")
    rdf_arguments(settings, args)
    assert args.year == expected


@pytest.mark.parametrize("operation", ["clean", "restore", "update"])
def test_retry_option_for_explicit_preparation(operation):
    _, parser = cli.parser()
    args = parser.parse_args(["rdf", operation, "--retry"])
    assert args.retry is True


def test_retry_is_not_available_for_automatic_startup():
    _, parser = cli.parser()
    with pytest.raises(SystemExit) as error:
        parser.parse_args(["rdf", "ensure", "--retry"])
    assert error.value.code == 2


def test_retry_respects_storage_lock(tmp_path, monkeypatch):
    settings, args = settings_for(tmp_path, "rdf", "clean", "--retry")
    marker = settings.data_dir / "preparing"
    marker.parent.mkdir(parents=True)
    marker.touch()
    monkeypatch.setattr(cli, "require_fuseki_stopped", lambda settings: None)
    with exclusive(settings.data_dir / ".operation.lock"):
        with pytest.raises(OSError):
            cli.dispatch(settings, args)
    assert marker.exists()
    assert not list(settings.data_dir.parent.glob(settings.data_dir.name + ".failed-*"))


@pytest.mark.parametrize("operation", ["clean", "ensure", "restore", "update"])
@pytest.mark.parametrize(
    "option,value",
    [("--url", "https://example.test/mesh.nt"), ("--mesh-sha256", "0" * 64)],
)
def test_removed_rdf_options_are_rejected(operation, option, value):
    _, parser = cli.parser()
    with pytest.raises(SystemExit) as error:
        parser.parse_args(["rdf", operation, option, value])
    assert error.value.code == 2


def test_removed_settings_do_not_supply_mesh_input(tmp_path, monkeypatch):
    write_ini(
        tmp_path, "[rdf]\nMESH_URL=https://example.test/mesh.nt\nMESH_SHA256=abc\n"
    )
    monkeypatch.setenv("MTW_MESH_URL", "https://example.test/override.nt")
    monkeypatch.setenv("MTW_MESH_SHA256", "def")
    settings, args = settings_for(tmp_path, "rdf", "clean")
    rdf_arguments(settings, args)
    assert args.mesh is None
    assert not hasattr(args, "url")
    assert not hasattr(args, "mesh_sha256")
    settings.data_dir.mkdir(parents=True)
    with pytest.raises(ValueError, match="local MeSH file"):
        RdfManager(settings).prepare(args)


def test_backup_input_is_not_consumed_as_backup_directory(tmp_path):
    settings, args = settings_for(
        tmp_path, "rdf", "restore", "--backup", "snapshot.nq.gz"
    )
    assert args.backup == Path("snapshot.nq.gz")
    assert settings.backup_dir == tmp_path / "_data/backups"


@pytest.mark.parametrize("source", ["ini", "environment", "override"])
def test_dataset_controls_stable_storage_paths(tmp_path, monkeypatch, source):
    write_ini(tmp_path, "[sparqlconf]\nSPARQL_DATASET=custom\n")
    assembler = tmp_path / "conf/mesh.ttl"
    assembler.write_text(
        assembler.read_text()
        .replace('"databases/mesh"', '"databases/custom"')
        .replace('"indexes/mesh"', '"indexes/custom"')
        .replace('"mesh"', '"custom"'),
        encoding="utf-8",
    )
    extra = []
    if source != "ini":
        write_ini(tmp_path, "[sparqlconf]\nSPARQL_DATASET=ignored\n")
        monkeypatch.setenv("MTW_SPARQL_DATASET", "custom")
    if source == "override":
        monkeypatch.setenv("MTW_SPARQL_DATASET", "ignored")
        extra = ["--set", "sparqlconf.SPARQL_DATASET=custom"]
    original = assembler.read_bytes()
    selected, _ = settings_for(tmp_path, "rdf", "serve", *extra)
    assert selected.data_dir == selected.fuseki_base / "databases/custom"
    assert selected.index_dir == selected.fuseki_base / "indexes/custom"
    assert assembler.read_bytes() == original


@pytest.mark.parametrize(
    "old,new",
    [
        ("databases/mesh", "databases/mesh2027"),
        ("indexes/mesh", "indexes/mesh2027"),
        ('"mesh"', '"other"'),
    ],
)
def test_assembler_mismatch_is_rejected_without_storage_changes(tmp_path, old, new):
    assembler = tmp_path / "conf/mesh.ttl"
    assembler.write_text(assembler.read_text().replace(old, new), encoding="utf-8")
    original = assembler.read_bytes()
    with pytest.raises(ValueError, match="must be.*SPARQL_DATASET"):
        settings_for(tmp_path, "rdf", "serve")
    assert assembler.read_bytes() == original
    assert not (tmp_path / "runtime").exists()


@pytest.mark.parametrize("dataset", ["../mesh", "mesh/other", "..", "E:mesh", ""])
def test_unsafe_dataset_names_are_rejected(tmp_path, dataset):
    write_ini(tmp_path, f"[sparqlconf]\nSPARQL_DATASET={dataset}\n")
    with pytest.raises(ValueError, match="single safe dataset name"):
        settings_for(tmp_path, "rdf", "serve")


@pytest.mark.parametrize("component", ["app", "worker"])
@pytest.mark.parametrize("selection", ["default", "MTW_CONFIG", "explicit"])
def test_server_configuration_selection(tmp_path, monkeypatch, component, selection):
    monkeypatch.delenv("MTW_CONFIG", raising=False)
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    active = write_ini(tmp_path, "[appconf]\nSERVER_NAME=active.example\n")
    (active.parent / "mtw-dist.ini").write_text(
        "[appconf]\nSERVER_NAME=template.example\n", encoding="utf-8"
    )
    alternative = active.with_name("alternative.ini")
    alternative.write_text(
        "[appconf]\nSERVER_NAME=alternative.example\n", encoding="utf-8"
    )
    arguments = []
    selected = active if selection == "default" else alternative
    if selection == "explicit":
        monkeypatch.setenv("MTW_CONFIG", str(active))
        arguments = [
            "--config",
            str(alternative),
        ]
    elif selection != "default":
        monkeypatch.setenv(selection, str(alternative))
    original = selected.read_bytes()
    runtime_paths = []

    def check_configuration(settings, args, manager):
        assert settings.config_path == selected
        runtime = manager.runtime_config()
        runtime_paths.append(runtime)
        assert manager.load_config(runtime)["appconf"]["SERVER_NAME"] == (
            "active.example" if selection == "default" else "alternative.example"
        )

    monkeypatch.setattr(cli, "launch", check_configuration)
    result = cli.main([component, *arguments])
    assert result == 0
    assert len(runtime_paths) == 1
    assert not runtime_paths[0].exists()
    assert selected.read_bytes() == original


@pytest.mark.parametrize("component", ["app", "worker"])
@pytest.mark.parametrize("selection", ["default", "explicit"])
def test_server_missing_configuration_reports_preparation(
    tmp_path, monkeypatch, caplog, component, selection
):
    monkeypatch.delenv("MTW_CONFIG", raising=False)
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    template = tmp_path / "conf/mtw-dist.ini"
    template.write_text("[appconf]\nSERVER_NAME=template.example\n", encoding="utf-8")
    missing = tmp_path / "conf/mtw.ini"
    arguments = []
    if selection == "explicit":
        write_ini(tmp_path)
        missing = tmp_path / "conf/missing.ini"
        arguments = ["--config", str(missing)]

    def unexpected_server(*args, **kwargs):
        pytest.fail("Server must not start without the selected INI")

    monkeypatch.setattr("waitress.create_server", unexpected_server)
    result = cli.main([component, *arguments])
    assert result == 1
    assert str(missing) in caplog.text
    assert f'mtw instance prepare --instance-dir "{tmp_path}"' in caplog.text
    assert "correct --config or MTW_CONFIG" in caplog.text
    assert not missing.exists()


def test_prepare_preserves_files_and_excludes_private_source_defaults(tmp_path):
    settings, _ = settings_for(tmp_path / "instance", "instance", "prepare")
    defaults = tmp_path / "defaults"
    write_ini(defaults)
    (defaults / "conf/cred").mkdir()
    (defaults / "conf/cred/mtw.secrets.ini").write_text("private", encoding="utf-8")
    template = defaults / "conf/cred/mtw.secrets.example.ini"
    template.write_text("[worker]\n# Public template\n", encoding="utf-8")
    settings.defaults = defaults
    manager = InstanceManager(settings)
    manager.prepare()
    selected_template = settings.instance_dir / "conf/cred/mtw.secrets.example.ini"
    assert selected_template.read_bytes() == template.read_bytes()
    private = settings.instance_dir / "conf/cred/mtw.secrets.ini"
    assert not private.exists()
    private.write_text("existing private settings", encoding="utf-8")
    selected_template.write_text("# retained template", encoding="utf-8")
    path = settings.instance_dir / "conf/mtw.ini"
    path.write_text("# retained", encoding="utf-8")
    manager.prepare()
    assert path.read_text(encoding="utf-8") == "# retained"
    assert private.read_text(encoding="utf-8") == "existing private settings"
    assert selected_template.read_text(encoding="utf-8") == "# retained template"
    assert not (settings.instance_dir / "db/mtw.db").exists()
    assert (settings.instance_dir / "_data/backups/sets").is_dir()


def test_prepare_copies_structure_resource_to_downloads(tmp_path):
    settings, _ = settings_for(tmp_path / "instance", "instance", "prepare")
    defaults = tmp_path / "defaults"
    write_ini(defaults)
    resource = defaults / "resources/mtw/structure.json"
    resource.parent.mkdir(parents=True)
    resource.write_text('{"descriptors": {}}', encoding="utf-8")
    settings.defaults = defaults
    manager = InstanceManager(settings)
    manager.prepare()
    selected = settings.instance_dir / "resources/mtw/structure.json"
    output = settings.instance_dir / "_data/out/structure.json"
    assert selected.read_bytes() == resource.read_bytes()
    assert output.read_bytes() == resource.read_bytes()
    assert not (settings.instance_dir / "conf/structure.json").exists()
    output.write_text("retained download", encoding="utf-8")
    manager.prepare()
    assert output.read_text(encoding="utf-8") == "retained download"
    output.unlink()
    selected.write_text("custom instance structure", encoding="utf-8")
    manager.prepare()
    assert output.read_text(encoding="utf-8") == "custom instance structure"


@pytest.mark.parametrize("legacy", [False, True])
def test_windows_prepare_leaves_configuration_to_operator(tmp_path, legacy, caplog):
    settings, _ = settings_for(tmp_path / "instance", "instance", "prepare")
    defaults = tmp_path / "defaults"
    defaults.mkdir()
    config = write_ini(defaults)
    config.rename(config.with_name("mtw-dist.ini"))
    settings.defaults = defaults
    assembler = defaults / "conf/mesh.ttl"
    assembler.write_text("# public assembler", encoding="utf-8")
    manager = InstanceManager(settings)
    selected = settings.instance_dir / "conf/mtw.ini"
    if legacy:
        selected.parent.mkdir(parents=True, exist_ok=True)
        selected.with_name("mtw-docker.ini").write_text("# old", encoding="utf-8")
    with caplog.at_level("INFO"):
        manager.prepare()
    assert "Copy conf/mtw-dist.ini to conf/mtw.ini manually" in caplog.text
    template = selected.with_name("mtw-dist.ini")
    assert template.read_bytes() == (defaults / "conf/mtw-dist.ini").read_bytes()
    assert not selected.exists()
    with pytest.raises(ValueError, match="Copy conf/mtw-dist.ini"):
        manager.runtime_config()
    settings.config_path = template
    with pytest.raises(ValueError, match="installation template"):
        manager.runtime_config()
    settings.config_path = selected
    assert settings.assembler == settings.instance_dir / "conf/mesh.ttl"
    assert settings.assembler.read_bytes() == assembler.read_bytes()
    settings.assembler.write_text("# retained assembler", encoding="utf-8")
    selected.write_text("# retained", encoding="utf-8")
    caplog.clear()
    with caplog.at_level("INFO"):
        manager.prepare()
    assert "Copy conf/mtw-dist.ini" not in caplog.text
    assert manager.selected_config() == selected
    assert selected.read_text(encoding="utf-8") == "# retained"
    assert settings.assembler.read_text(encoding="utf-8") == "# retained assembler"


def test_frozen_cli_database_uses_selected_instance(tmp_path, monkeypatch):
    settings, _ = settings_for(tmp_path / "instance", "instance", "prepare")
    write_ini(settings.instance_dir)
    manager = InstanceManager(settings)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "package/mtw.exe"))
    assert manager.database_path() == settings.instance_dir / "db/mtw.db"


def test_runtime_overrides_preserve_source_and_clean_temporary_file(
    tmp_path, monkeypatch
):
    path = write_ini(tmp_path)
    original = path.read_bytes()
    monkeypatch.setenv("MTW_WORKER_HOST_URL", "http://worker:5903/")
    monkeypatch.setenv("MTW_API_STATUS", "private")
    settings, _ = settings_for(tmp_path, "instance", "validate")
    manager = InstanceManager(settings)
    temporary = manager.runtime_config()
    copied = manager.load_config(temporary)
    assert copied["worker"]["WORKER_HOST"] == "http://worker:5903/"
    assert copied["worker"]["API_STATUS"] == "private"
    assert path.read_bytes() == original
    manager.close()
    assert not temporary.exists()


@pytest.mark.parametrize("kind", ["missing", "corrupt"])
def test_failed_sqlite_restore_creates_no_replacement(tmp_path, kind):
    settings, _ = settings_for(
        tmp_path, "instance", "restore-sqlite", "--database", "unused"
    )
    source = tmp_path / "source.bak"
    if kind == "corrupt":
        source.write_bytes(b"not SQLite")
    with pytest.raises(sqlite3.Error):
        InstanceManager(settings).restore_sqlite(source)
    assert not (tmp_path / "db/mtw.db").exists()


def test_sqlite_backup_and_restore_preserve_data_and_refuse_overwrite(tmp_path):
    settings, _ = settings_for(tmp_path, "instance", "backup-sqlite")
    source = tmp_path / "db/mtw.db"
    database(source)
    manager = InstanceManager(settings)
    manager.backup_sqlite("snapshot.bak")
    backup = settings.backup_dir / "db/snapshot.bak"
    before = backup.read_bytes()
    with pytest.raises(FileExistsError):
        manager.backup_sqlite("snapshot.bak")
    assert backup.read_bytes() == before
    settings.instance_dir = tmp_path / "restored"
    restored = InstanceManager(settings)
    restored.restore_sqlite(backup)
    with closing(sqlite3.connect(settings.instance_dir / "db/mtw.db")) as connection:
        assert connection.execute("SELECT * FROM retained").fetchall() == [
            (73, "original hash and snapshot")
        ]
    with pytest.raises(FileExistsError):
        restored.restore_sqlite(backup)


@pytest.mark.parametrize("revisions", [None, [], ["older"], ["future"], ["a", "b"]])
def test_restore_rejects_unsupported_version_but_legacy_backup_remains_available(
    tmp_path, revisions
):
    settings, _ = settings_for(tmp_path, "instance", "backup-sqlite")
    source = tmp_path / "db/mtw.db"
    database(source)
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("DROP TABLE alembic_version")
        if revisions is not None:
            connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
            connection.executemany(
                "INSERT INTO alembic_version VALUES (?)", [(r,) for r in revisions]
            )
    manager = InstanceManager(settings)
    manager.backup_sqlite("legacy.bak")
    backup = settings.backup_dir / "db/legacy.bak"
    before = backup.read_bytes()
    settings.instance_dir = tmp_path / "restored"
    with pytest.raises(ValueError, match="Unsupported database version for restore"):
        InstanceManager(settings).restore_sqlite(backup)
    assert not settings.instance_dir.exists()
    assert backup.read_bytes() == before


def test_existing_instance_missing_database_cannot_initialize(tmp_path):
    write_ini(tmp_path)
    (tmp_path / ".docker-database-initialized").touch()
    settings, _ = settings_for(tmp_path, "instance", "init")
    with pytest.raises(ValueError, match="initialization refused"):
        InstanceManager(settings).initialize()
    assert not (tmp_path / "db/mtw.db").exists()


def test_tampered_bundle_is_rejected_before_destination_changes(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "management.db").write_bytes(b"tampered")
    (bundle / "manifest.json").write_text(
        json.dumps({"format": 1, "files": {"management.db": "0" * 64}}),
        encoding="utf-8",
    )
    settings, args = settings_for(
        tmp_path / "destination", "instance", "restore", "--bundle", str(bundle)
    )
    with pytest.raises(ValueError, match="checksum"):
        InstanceManager(settings).restore(args)
    assert not settings.instance_dir.exists()


def test_year_update_retains_history_and_keys(tmp_path):
    write_ini(tmp_path)
    keys = tmp_path / "conf/mtw-admin.tmp"
    keys.write_bytes(b"retain keys")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "derived").touch()
    settings, _ = settings_for(
        tmp_path, "instance", "update-year", "--target-year", "2028"
    )
    manager = InstanceManager(settings)
    manager.update_year(2028)
    manager.update_year(2028)
    config = manager.load_config(settings.config_path)
    assert config["appconf"]["PREV_YEARS"] == "2026,2027"
    assert config["appconf"]["PREV_YEAR_DEF"] == "2027"
    assert keys.read_bytes() == b"retain keys"
    assert not list(cache.iterdir())


def test_maintenance_flag_released_on_exception_and_stale_flag_retained(tmp_path):
    flag = tmp_path / "temp/_lockdb.lock"
    with pytest.raises(RuntimeError):
        with maintenance(tmp_path):
            assert flag.exists()
            raise RuntimeError
    assert not flag.exists()
    flag.touch()
    with pytest.raises(FileExistsError):
        with maintenance(tmp_path):
            pytest.fail("stale flag must block maintenance")
    assert flag.exists()


def test_lock_contends_across_processes_and_releases(tmp_path):
    path = tmp_path / "store.lock"
    script = "from mtw.locking import exclusive; from pathlib import Path; import sys\ntry:\n with exclusive(Path(sys.argv[1])): pass\nexcept OSError: sys.exit(7)"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[3] / "src"))
    with exclusive(path):
        assert (
            subprocess.run(
                [sys.executable, "-c", script, str(path)], env=env
            ).returncode
            == 7
        )
    assert (
        subprocess.run([sys.executable, "-c", script, str(path)], env=env).returncode
        == 0
    )
    assert path.exists()


def test_child_is_reaped_on_exception():
    with pytest.raises(RuntimeError):
        with child([sys.executable, "-c", "import time; time.sleep(120)"]) as process:
            raise RuntimeError
    assert process.poll() is not None


def test_offline_command_refuses_running_app(tmp_path):
    with exclusive(tmp_path / ".app.lock"):
        assert cli.main(["--instance-dir", str(tmp_path), "instance", "prepare"]) == 1
    assert not (tmp_path / "conf/mtw.ini").exists()


@pytest.mark.parametrize(
    "tool, main_class",
    [
        ("riot", "riotcmd.riot"),
        ("tdb2.tdbloader", "tdb2.tdbloader"),
        ("tdb2.tdbdump", "tdb2.tdbdump"),
        ("tdb2.tdbquery", "tdb2.tdbquery"),
    ],
)
def test_java_tools_use_argument_lists_without_batch_files(tmp_path, tool, main_class):
    (tmp_path / "lib").mkdir()
    command = java_command(tool, "java", tmp_path)
    assert command == [
        "java",
        "-cp",
        str(tmp_path / "lib/*"),
        main_class,
    ]


def test_direct_java_uses_supplied_options(tmp_path):
    assert java_command(
        "java",
        "custom-java",
        tmp_path,
        ("--add-modules=jdk.incubator.vector", "-Xmx2g"),
    ) == [
        "custom-java",
        "--add-modules=jdk.incubator.vector",
        "-Xmx2g",
    ]
    assert java_command("java", "custom-java", tmp_path) == ["custom-java"]


def test_fuseki_health_reuses_ping(tmp_path, monkeypatch, capsys):
    requested = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(
        cli,
        "urlopen",
        lambda url, timeout: requested.append((url, timeout)) or Response(),
    )
    assert cli.main(["--instance-dir", str(tmp_path), "fuseki-health"]) == 0
    assert requested == [("http://127.0.0.1:3030/$/ping", 3)]
    assert capsys.readouterr().out == "OK\n"


@pytest.mark.parametrize("windows", [False, True])
def test_fuseki_health_reports_stopped(tmp_path, monkeypatch, capsys, caplog, windows):
    reason = ConnectionRefusedError(errno.ECONNREFUSED, "refused")
    if windows:
        reason = OSError("refused")
        reason.winerror = 10061

    def refused_ping(*args, **kwargs):
        raise URLError(reason)

    monkeypatch.setattr(cli, "urlopen", refused_ping)
    assert cli.main(["--instance-dir", str(tmp_path), "fuseki-health"]) == 1
    assert capsys.readouterr().out == "STOPPED\n"
    assert not caplog.records


@pytest.mark.parametrize(
    "error",
    [
        URLError(TimeoutError("timed out")),
        TimeoutError("timed out"),
        URLError(OSError("name resolution failed")),
        HTTPError("http://localhost:3030/$/ping", 401, "Unauthorized", {}, None),
        ValueError("Service is not ready"),
    ],
)
def test_fuseki_health_keeps_inconclusive_errors(
    tmp_path, monkeypatch, capsys, caplog, error
):
    def failed_ping(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "urlopen", failed_ping)
    assert cli.main(["--instance-dir", str(tmp_path), "fuseki-health"]) == 1
    assert capsys.readouterr().out == ""
    assert "Operation failed" in caplog.text


@pytest.mark.parametrize(
    "arguments",
    [
        ("backup",),
        ("rdf", "backup"),
        ("rdf", "clean"),
        ("rdf", "restore"),
        ("rdf", "update"),
        ("rdf", "ensure"),
    ],
)
def test_offline_rdf_refuses_running_fuseki_before_locks(
    tmp_path, monkeypatch, caplog, arguments
):
    requested = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def unexpected_work(*args, **kwargs):
        pytest.fail("Offline work must not start while Fuseki responds")

    monkeypatch.setattr(cli, "exclusive", unexpected_work)
    monkeypatch.setattr(RdfManager, "prepare", unexpected_work)
    monkeypatch.setattr(RdfManager, "backup", unexpected_work)
    monkeypatch.setattr(RdfManager, "backup_rdf", unexpected_work)
    monkeypatch.setattr(
        cli,
        "urlopen",
        lambda url, timeout: requested.append((url, timeout)) or Response(),
    )
    monkeypatch.setenv("MTW_FUSEKI_BIND", "localhost")
    monkeypatch.setenv("MTW_FUSEKI_PORT", "4040")
    assert cli.main(["--instance-dir", str(tmp_path), *arguments]) == 1
    assert requested == [("http://localhost:4040/$/ping", 3)]
    assert "Fuseki is running. Stop Fuseki" in caplog.text
    assert not (tmp_path / "runtime/databases/mesh").exists()
    assert not (tmp_path / "temp/_lockdb.lock").exists()


@pytest.mark.parametrize(
    "error",
    [
        URLError(TimeoutError("timed out")),
        TimeoutError("timed out"),
        URLError(OSError("name resolution failed")),
        HTTPError("http://localhost:3030/$/ping", 401, "Unauthorized", {}, None),
    ],
)
def test_offline_rdf_refuses_inconclusive_health_check(
    tmp_path, monkeypatch, caplog, error
):
    def failed_ping(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "urlopen", failed_ping)
    assert cli.main(["--instance-dir", str(tmp_path), "rdf", "backup"]) == 1
    assert "Cannot confirm that Fuseki is stopped" in caplog.text
    assert not (tmp_path / "runtime/databases/mesh").exists()


def test_ensure_checks_metadata_without_taking_serving_lock(tmp_path, monkeypatch):
    def unexpected_ping(*args, **kwargs):
        pytest.fail("Completed ensure must not check Fuseki health")

    monkeypatch.setattr(cli, "urlopen", unexpected_ping)
    settings, args = settings_for(tmp_path, "rdf", "ensure", "--target-year", "2027")
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / "Data-0001").mkdir()
    (settings.data_dir / "ready.json").write_text(
        json.dumps({"year": 2026, "source_ns": "http://id.nlm.nih.gov/mesh/"}),
        encoding="utf-8",
    )
    rdf_arguments(settings, args)
    with pytest.raises(ValueError, match="does not match"):
        RdfManager(settings).ensure(args)


def test_serve_retains_exclusive_lock_until_child_finishes(tmp_path, monkeypatch):
    settings, args = settings_for(tmp_path, "rdf", "serve")
    InstanceManager(settings).prepare()
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / "Data-0001").mkdir()
    settings.index_dir.mkdir(parents=True)
    (settings.index_dir / "segments_1").touch()
    (settings.data_dir / "ready.json").write_text("{}", encoding="utf-8")
    calls = []

    def run(self, *command, **kwargs):
        with pytest.raises(OSError):
            with exclusive(settings.data_dir / ".operation.lock"):
                pass
        calls.append(command)

    monkeypatch.setattr(RdfManager, "run", run)
    cli.dispatch(settings, args)
    assert "--ping" in calls[0]
    assert "FusekiMainCmd" in " ".join(calls[0])


def test_database_migration_is_explicit_and_receives_resolved_config(
    tmp_path, monkeypatch
):
    from mtw import database_migrate

    write_ini(tmp_path)
    calls = []
    monkeypatch.setattr(database_migrate, "main", lambda argv: calls.append(argv))
    assert cli.main(["--instance-dir", str(tmp_path), "database", "migrate"]) == 0
    assert "--upgrade" not in calls[0]
    assert not Path(calls[0][calls[0].index("--config") + 1]).exists()
    assert (
        cli.main(["database", "migrate", "--instance-dir", str(tmp_path), "--upgrade"])
        == 0
    )
    assert "--upgrade" in calls[1]


@pytest.mark.parametrize("packaged", [False, True])
def test_new_instance_initialization_and_restart_preserve_identity(
    tmp_path, monkeypatch, packaged
):
    if packaged:
        import setuptools
        from setuptools.command.build_py import build_py
        from mtw import config

        with monkeypatch.context() as patch:
            patch.setattr(setuptools, "setup", lambda **kwargs: None)
            namespace = runpy.run_path(
                str(Path(__file__).resolve().parents[3] / "setup.py")
            )
            builder = namespace["BuildWithDefaults"](setuptools.Distribution())
            builder.build_lib = str(tmp_path / "build")
            patch.setattr(build_py, "run", lambda self: None)
            builder.run()
        defaults = Path(builder.build_lib) / "mtw/defaults"
        assert not (defaults / "conf/pid_counter.json").exists()
        assert not (defaults / "conf/mtw-admin.tmp").exists()
        assert not (defaults / "conf/cred/mtw.secrets.ini").exists()
        monkeypatch.setattr(config, "defaults_directory", lambda: defaults)
    monkeypatch.setenv("MTW_DATABASE_TYPE", "sqlite")
    monkeypatch.setenv("MTW_SQLITE_DB", "mtw")
    arguments = ["--instance-dir", str(tmp_path), "instance"]
    assert cli.main([*arguments, "prepare"]) == 0
    assert cli.main([*arguments, "init"]) == 0
    keys = tmp_path / "conf/mtw-admin.tmp"
    counter = tmp_path / "conf/pid_counter.json"
    template = tmp_path / "resources/mtw/pid_counter.json"
    assert counter.read_bytes() == template.read_bytes()
    original = keys.read_bytes(), counter.read_bytes()
    assert cli.main([*arguments, "init"]) == 0
    assert (keys.read_bytes(), counter.read_bytes()) == original
    with closing(sqlite3.connect(tmp_path / "db/mtw.db")) as connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0001_utc",)
    counter.unlink()
    assert cli.main([*arguments, "init"]) == 1
    assert not counter.exists()
    assert cli.main([*arguments, "init", "--empty-counter"]) == 0
    assert counter.read_bytes() == template.read_bytes()
    retained = b'{"cpid_count":73,"issued":[],"issued_for":[]}'
    counter.write_bytes(retained)
    (tmp_path / ".docker-database-initialized").unlink()
    assert cli.main([*arguments, "init", "--empty-counter"]) == 0
    assert counter.read_bytes() == retained


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(
            errno.ENOENT, "No such file or directory", "missing-file.json"
        ),
        FileNotFoundError("Required file missing: missing-file.json"),
    ],
)
def test_initialization_reports_missing_file(tmp_path, monkeypatch, caplog, error):
    def missing_file(settings, args):
        raise error

    monkeypatch.setattr(cli, "dispatch", missing_file)
    assert cli.main(["--instance-dir", str(tmp_path), "instance", "init"]) == 1
    assert "Operation failed (FileNotFoundError)" in caplog.text
    assert "missing-file.json" in caplog.text


def test_initialization_reports_missing_counter_template(tmp_path, caplog):
    arguments = ["--instance-dir", str(tmp_path), "instance"]
    assert cli.main([*arguments, "prepare"]) == 0
    template = tmp_path / "resources/mtw/pid_counter.json"
    template.unlink()
    assert cli.main([*arguments, "init", "--empty-counter"]) == 1
    assert "Missing concept counter template" in caplog.text
    assert str(template) in caplog.text
    assert not (tmp_path / "conf/pid_counter.json").exists()
    assert not (tmp_path / "conf/mtw-admin.tmp").exists()


@pytest.mark.parametrize("legacy", [False, True])
def test_portable_bundle_roundtrip_preserves_config_keys_and_rows(
    tmp_path, monkeypatch, legacy
):
    monkeypatch.setenv("MTW_DATABASE_TYPE", "sqlite")
    monkeypatch.setenv("MTW_SQLITE_DB", "mtw")
    source = tmp_path / "source"
    config = write_ini(source)
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "[appconf]\n", "[appconf]\nDATABASE_TYPE=mssql\n"
        ),
        encoding="utf-8",
    )
    (source / "conf/mtw-admin.tmp").write_text(
        "[adminconf]\nADMINNAME=admin\nADMINPASS=original_hash\nSECRET_KEY=original_secret\n[worker]\nAPI_KEY=original_key\n",
        encoding="utf-8",
    )
    (source / "conf/pid_counter.json").write_text(
        '{"cpid_count":73,"issued":[],"issued_for":[]}', encoding="utf-8"
    )
    database(source / "db/mtw.db")
    settings, _ = settings_for(source, "backup")
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / "Data-0001").mkdir()
    (settings.data_dir / "ready.json").write_text("{}", encoding="utf-8")

    def dump(self, command, target):
        target.write_bytes(b"synthetic RDF dump")

    monkeypatch.setattr(RdfManager, "dump_gzip", dump)
    RdfManager(settings).backup("snapshot")
    bundle = settings.backup_dir / "sets/snapshot"
    destination = tmp_path / "restored"
    if legacy:
        import hashlib

        with (
            closing(sqlite3.connect(bundle / "management.db")) as connection,
            connection,
        ):
            connection.execute("DROP TABLE alembic_version")
        manifest_path = bundle / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"]["management.db"] = hashlib.sha256(
            (bundle / "management.db").read_bytes()
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    restored_settings, args = settings_for(
        destination, "instance", "restore", "--bundle", str(bundle)
    )
    if legacy:
        with pytest.raises(
            ValueError, match="Unsupported database version for restore"
        ):
            InstanceManager(restored_settings).restore(args)
        assert not destination.exists()
        return
    InstanceManager(restored_settings).restore(args)
    for name in ("mtw-admin.tmp", "pid_counter.json"):
        assert (destination / "conf" / name).read_bytes() == (
            source / "conf" / name
        ).read_bytes()
    manager = InstanceManager(restored_settings)
    assert manager.load_config(destination / "conf/mtw.ini") == manager.load_config(
        source / "conf/mtw.ini"
    )
    with closing(sqlite3.connect(destination / "db/mtw.db")) as connection:
        assert connection.execute("SELECT id FROM retained").fetchall() == [(73,)]


def test_rdf_backup_dispatches_named_dump(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO", logger="mtw")
    calls = []
    monkeypatch.setattr(RdfManager, "backup_rdf", lambda self, name: calls.append(name))
    assert (
        cli.main(
            [
                "rdf",
                "backup",
                "--instance-dir",
                str(tmp_path),
                "--name",
                "snapshot.nq.gz",
            ]
        )
        == 0
    )
    assert calls == ["snapshot.nq.gz"]
    assert "Stop the MTW app, worker, and Fuseki" in caplog.text


@pytest.mark.parametrize(
    "arguments",
    [("backup", "--management-name", "mtw.db"), ("rdf", "backup")],
)
@pytest.mark.parametrize("incomplete", [False, True])
def test_rdf_backup_reports_unprepared_storage(tmp_path, caplog, arguments, incomplete):
    caplog.set_level("INFO", logger="mtw")
    settings, _ = settings_for(tmp_path, *arguments)
    data = settings.data_dir
    data.mkdir(parents=True)
    if incomplete:
        (data / "ready.json").write_text("{}", encoding="utf-8")
        (data / "preparing").touch()
    assert cli.main(["--instance-dir", str(tmp_path), *arguments]) == 1
    assert "Stop the MTW app, worker, and Fuseki" in caplog.text
    assert str(data) in caplog.text
    if incomplete:
        assert "RDF preparation is incomplete" in caplog.text
        assert "Retain the directory for recovery" in caplog.text
    else:
        assert (
            "Check tdb2:location in the selected assembler and FUSEKI_BASE"
            in caplog.text
        )
        assert "--assembler FILE" in caplog.text


@pytest.mark.parametrize("component", ["app", "worker"])
@pytest.mark.parametrize(
    "arguments", [("backup",), ("instance", "backup-sqlite"), ("rdf", "backup")]
)
def test_backups_refuse_running_services(tmp_path, monkeypatch, component, arguments):
    def unexpected_backup(*args, **kwargs):
        pytest.fail("Backup must not start while a service is running")

    monkeypatch.setattr(InstanceManager, "backup_sqlite", unexpected_backup)
    monkeypatch.setattr(RdfManager, "backup", unexpected_backup)
    monkeypatch.setattr(RdfManager, "backup_rdf", unexpected_backup)
    with exclusive(tmp_path / f".{component}.lock"):
        assert cli.main(["--instance-dir", str(tmp_path), *arguments]) == 1
    assert not (tmp_path / "temp/_lockdb.lock").exists()


@pytest.mark.parametrize(
    ("arguments", "manager", "method"),
    [
        (("backup",), RdfManager, "backup"),
        (("instance", "backup-sqlite"), InstanceManager, "backup_sqlite"),
        (("rdf", "backup"), RdfManager, "backup_rdf"),
    ],
)
def test_backups_hold_service_locks(tmp_path, monkeypatch, arguments, manager, method):
    calls = []

    def check_locks(*args):
        for component in ("app", "worker"):
            with pytest.raises(OSError):
                with exclusive(tmp_path / f".{component}.lock"):
                    pytest.fail("Service must not start during backup")
        assert (tmp_path / "temp/_lockdb.lock").is_file()
        calls.append(True)

    monkeypatch.setattr(manager, method, check_locks)
    monkeypatch.setattr(
        InstanceManager, "require_sqlite", lambda self: tmp_path / "mtw.db"
    )
    assert cli.main(["--instance-dir", str(tmp_path), *arguments]) == 0
    assert calls == [True]
    assert not (tmp_path / "temp/_lockdb.lock").exists()


def test_failed_streamed_dump_removes_partial_output(tmp_path, monkeypatch):
    settings, _ = settings_for(tmp_path, "rdf", "backup")
    manager = RdfManager(settings)
    monkeypatch.setattr(manager, "command", lambda arguments: arguments)
    target = tmp_path / "snapshot.nq.gz"
    command = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.write('partial'); sys.exit(1)",
    ]
    with pytest.raises(subprocess.CalledProcessError):
        manager.dump_gzip(command, target)
    assert not target.exists()
    target.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        manager.dump_gzip(command, target)
    assert target.read_bytes() == b"original"
