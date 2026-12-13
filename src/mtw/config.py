"""Resolve deployment-neutral CLI settings without importing Flask."""

import argparse
import configparser
from dataclasses import dataclass
import os
from pathlib import Path
import tempfile

ENV_SETTINGS = {
    ("appconf", "DATABASE_TYPE"): "MTW_DATABASE_TYPE",
    ("appconf", "SQLITE_DB"): "MTW_SQLITE_DB",
    ("appconf", "CSRF_COOKIE_SECURE"): "MTW_CSRF_COOKIE_SECURE",
    ("appconf", "DEV_DISABLE_CSRF"): "MTW_DEV_DISABLE_CSRF",
    ("appconf", "SESSIONS"): "MTW_SESSIONS",
    ("worker", "WORKER_HOST"): "MTW_WORKER_HOST_URL",
    ("worker", "API_STATUS"): "MTW_API_STATUS",
    ("sparqlconf", "SPARQL_HOST"): "MTW_SPARQL_HOST",
    ("sparqlconf", "SPARQL_DATASET"): "MTW_SPARQL_DATASET",
}

PATH_ENVIRONMENT = {
    "JENA_HOME": "JENA_HOME",
    "FUSEKI_HOME": "FUSEKI_HOME",
    "FUSEKI_BASE": "FUSEKI_BASE",
}


def environment_config(config: configparser.ConfigParser) -> None:
    """Apply the same public environment overrides during startup and restore."""
    for (section, option), variable in ENV_SETTINGS.items():
        value = os.getenv(variable)
        if value is not None:
            if not config.has_section(section):
                config.add_section(section)
            config.set(section, option, value)
            if option == "SQLITE_DB":
                config.remove_option("appconf", "DATABASE_NAME")


def defaults_directory() -> Path:
    """Find packaged public defaults, or repository defaults in an editable install."""
    packaged = Path(__file__).parent / "defaults"
    return packaged if packaged.is_dir() else Path(__file__).parents[2] / "instance"


@dataclass
class Settings:
    """Paths and resolved literal INI values for one command invocation."""

    instance_dir: Path
    config_path: Path
    config: configparser.ConfigParser
    data_dir: Path
    backup_dir: Path
    management_dir: Path
    jena_home: Path
    fuseki_home: Path
    assembler: Path
    java: str
    defaults: Path
    overrides: frozenset[tuple[str, str]] = frozenset()
    index_dir: Path | None = None
    fuseki_base: Path | None = None

    def overlay(self, config: configparser.ConfigParser) -> None:
        """Apply deployment overrides to another source INI without saving them."""
        environment_config(config)
        for section, option in self.overrides:
            if not config.has_section(section):
                config.add_section(section)
            config.set(section, option, self.config.get(section, option))

    def value(self, option: str, default: str = "", section: str = "management") -> str:
        """Read an environment override or INI value."""
        if (section, option.upper()) in self.overrides:
            return self.config.get(section, option)
        return os.environ.get(
            PATH_ENVIRONMENT.get(option, "MTW_" + option),
            self.config.get(section, option, fallback=default),
        )

    def runtime_config(self) -> Path:
        """Write a unique temporary configuration. The caller must delete it."""
        with tempfile.NamedTemporaryFile(
            prefix="mtw-", suffix=".ini", mode="w", encoding="utf-8", delete=False
        ) as stream:
            self.config.write(stream)
            return Path(stream.name)


def resolve(args: argparse.Namespace) -> Settings:
    """Apply CLI, environment, INI, and default precedence in that order."""
    instance = Path(
        args.instance_dir or os.getenv("MTW_INSTANCE_DIR", "instance")
    ).resolve()
    selected = args.config or os.getenv("MTW_CONFIG") or os.getenv("MTW_INSTALL_CONFIG")
    config_path = Path(selected).resolve() if selected else instance / "conf/mtw.ini"
    config = configparser.ConfigParser(interpolation=None)
    overrides = set()
    if config_path.is_file():
        with config_path.open(encoding="utf-8-sig") as stream:
            config.read_file(stream)
    environment_config(config)
    for assignment in args.set_values:
        key, separator, value = assignment.partition("=")
        section, dot, option = key.partition(".")
        if not separator or not dot or not section or not option:
            raise ValueError("--set requires SECTION.OPTION=VALUE")
        if section not in {"appconf", "worker", "sparqlconf", "management", "rdf"}:
            raise ValueError("--set does not accept private configuration sections")
        if not config.has_section(section):
            config.add_section(section)
        config.set(section, option, value)
        overrides.add((section, option.upper()))

    def path(name: str, default: Path) -> Path:
        cli = getattr(args, name.lower(), None)
        environment = (
            None
            if ("management", name) in overrides
            else os.getenv(PATH_ENVIRONMENT.get(name, "MTW_" + name))
        )
        value = cli or environment
        if value:
            return Path(value).resolve()
        value = config.get("management", name, fallback="")
        if value:
            return (config_path.parent / value).resolve()
        return default.resolve()

    default_dir = defaults_directory()
    data = path("DATA_DIR", instance / "rdf")
    assembler = path("ASSEMBLER", default_dir / "conf/mesh_Jena5.ttl")
    index = None
    assembler_paths = args.assembler_paths
    if assembler_paths is None:
        configured = config.get("management", "ASSEMBLER_PATHS", fallback="false")
        if ("management", "ASSEMBLER_PATHS") not in overrides:
            configured = os.getenv("MTW_ASSEMBLER_PATHS", configured)
        try:
            assembler_paths = configparser.ConfigParser.BOOLEAN_STATES[
                configured.lower()
            ]
        except KeyError as error:
            raise ValueError("ASSEMBLER_PATHS must be a boolean") from error
    if assembler_paths and args.command in {"rdf", "backup"}:
        from rdflib import Graph, Literal, URIRef

        graph = Graph().parse(assembler, format="turtle")
        locations = []
        for predicate in (
            "http://jena.apache.org/2016/tdb#location",
            "http://jena.apache.org/text#directory",
        ):
            values = list(graph.objects(None, URIRef(predicate)))
            if (
                len(values) != 1
                or not isinstance(values[0], Literal)
                or not str(values[0])
            ):
                raise ValueError(
                    "Assembler must define one database and one index location"
                )
            locations.append(Path(str(values[0])).resolve())
        data, index = locations
        if data == index or data in index.parents or index in data.parents:
            raise ValueError(
                "Assembler database and index paths must be separate directories"
            )
        if args.data_dir:
            raise ValueError("--assembler-paths cannot be combined with --data-dir")
    jena = path("JENA_HOME", Path("jena"))
    fuseki_home = path("FUSEKI_HOME", Path("fuseki"))
    base_configured = args.fuseki_base or config.get(
        "management", "FUSEKI_BASE", fallback=""
    )
    if ("management", "FUSEKI_BASE") not in overrides:
        base_configured = base_configured or os.getenv("FUSEKI_BASE")
    fuseki_base = path("FUSEKI_BASE", Path.cwd()) if base_configured else None
    return Settings(
        instance,
        config_path,
        config,
        data,
        path("BACKUP_DIR", instance / "_data/backups"),
        path("MANAGEMENT_DIR", instance / "db"),
        jena,
        fuseki_home,
        assembler,
        args.java
        or os.getenv("MTW_JAVA")
        or config.get("management", "JAVA", fallback="java"),
        default_dir,
        frozenset(overrides),
        index,
        fuseki_base,
    )


def rdf_arguments(settings: Settings, args: argparse.Namespace) -> None:
    """Resolve preparation arguments, retaining the legacy [docker] aliases."""
    config = settings.config
    for option in ("MESH_FILE", "MESH_URL", "MESH_SHA256"):
        current = config.get("rdf", option, fallback=None)
        legacy = config.get("docker", option, fallback=None)
        if current and legacy and current != legacy:
            raise ValueError(f"Conflicting [rdf] and [docker] {option}")

    def value(option: str, default: str = "") -> str:
        return settings.value(
            option, config.get("docker", option, fallback=default), section="rdf"
        )

    args.year = (
        args.year
        if args.year is not None
        else int(
            os.getenv("MTW_YEAR") or config.get("appconf", "TARGET_YEAR", fallback="0")
        )
    )
    args.source_ns = (
        args.source_ns
        or os.getenv("MTW_SOURCE_NS")
        or config.get("sparqlconf", "SOURCE_NS", fallback="http://id.nlm.nih.gov/mesh/")
    )
    if args.operation in {"clean", "ensure", "update"} and not (args.mesh or args.url):
        filename = value("MESH_FILE")
        args.mesh = (
            (settings.config_path.parent / filename).resolve() if filename else None
        )
        args.url = (
            None
            if args.mesh
            else value(
                "MESH_URL", "https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/mesh.nt.gz"
            )
        )
    args.mesh_sha256 = args.mesh_sha256 or value("MESH_SHA256") or None
