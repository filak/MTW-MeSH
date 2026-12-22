"""Instance and data paths shared by management and standalone commands."""

import os
from pathlib import Path


def instance_directory(selected: str | Path | None = None) -> Path:
    """Resolve an explicit instance, the environment, or the native default."""
    return Path(selected or os.getenv("MTW_INSTANCE_DIR") or "instance").resolve()


def data_directory(instance: str | Path) -> Path:
    """Resolve the optional data override independently of Fuseki storage."""
    return Path(os.getenv("MTW_DATA_DIR") or Path(instance) / "_data").resolve()


def rdf_input_path(filename: str | Path, instance: str | Path) -> Path:
    """Resolve relative paths under data, with bare filenames under RDF imports."""
    path = Path(filename)
    if path == Path(path.name):
        path = data_directory(instance) / "imports/rdf" / path
    elif not path.is_absolute():
        path = data_directory(instance) / path
    return path.resolve()
