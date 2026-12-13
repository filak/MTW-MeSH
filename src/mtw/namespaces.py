"""Streaming namespace replacement shared with the standalone MeSH tool."""

import gzip
from pathlib import Path
import re

MESH_NAMESPACE = "http://id.nlm.nih.gov/mesh/"
VERSIONED_MESH = re.compile(r"<http://id\.nlm\.nih\.gov/mesh/[0-9]{4}/")


def _open_source(source: Path):
    opener = gzip.open if source.suffix.lower() == ".gz" else open
    return opener(source, "rt", encoding="utf-8")


def replace_namespaces(
    source: Path, target: Path, pattern: re.Pattern[str], replacement: str
) -> int:
    """Replace URI prefixes line by line and write gzip output."""
    count = 0
    with (
        _open_source(source) as stream,
        gzip.open(target, "wt", encoding="utf-8") as output,
    ):
        for line in stream:
            output.write(pattern.sub(lambda match: replacement, line))
            count += 1
    return count


def normalize_mesh(source: Path, target: Path) -> Path:
    """Return a normalized gzip copy only if a versioned MeSH prefix occurs."""
    with _open_source(source) as stream:
        if not any(VERSIONED_MESH.search(line) for line in stream):
            return source
    replace_namespaces(source, target, VERSIONED_MESH, "<" + MESH_NAMESPACE)
    return target
