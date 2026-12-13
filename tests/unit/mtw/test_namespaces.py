"""Checks for namespace replacement shared with the standalone tool."""

import gzip
from pathlib import Path
import runpy

import pytest

from mtw.namespaces import normalize_mesh


@pytest.mark.parametrize("compressed", [False, True])
def test_normalization_preserves_nonversioned_prefixes_and_literals(
    tmp_path, compressed
):
    source = tmp_path / ("mesh.nt.gz" if compressed else "mesh.nt")
    content = (
        "<http://id.nlm.nih.gov/mesh/2026/D1> <urn:p> "
        '"http://id.nlm.nih.gov/mesh/2026/D1" .\n'
        "<http://id.nlm.nih.gov/mesh/123/D1> <urn:p> "
        "<https://id.nlm.nih.gov/mesh/2026/D1> .\n"
    )
    if compressed:
        with gzip.open(source, "wt", encoding="utf-8") as output:
            output.write(content)
    else:
        source.write_text(content, encoding="utf-8")
    target = tmp_path / "normalized.nt.gz"
    assert normalize_mesh(source, target) == target
    with gzip.open(target, "rt", encoding="utf-8") as stream:
        assert stream.read() == content.replace(
            "<http://id.nlm.nih.gov/mesh/2026/", "<http://id.nlm.nih.gov/mesh/"
        )


def test_standalone_tool_keeps_namespace_replacement_interface(tmp_path):
    tool = Path(__file__).resolve().parents[3] / "src/tools/update-ns.py"
    source = tmp_path / "mesh.nt"
    source.write_text("<urn:old:s> <urn:p> <urn:old:o> .\n", encoding="utf-8")
    target = tmp_path / "output.nt.gz"
    result = runpy.run_path(str(tool))["updateNS"](
        str(source), "urn:old:", "urn:new:", str(target)
    )
    assert result == {"triplesCount": 1}
    with gzip.open(target, "rt", encoding="utf-8") as stream:
        assert stream.read() == "<urn:new:s> <urn:p> <urn:new:o> .\n"
