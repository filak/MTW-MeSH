"""Input safety checks for the legacy N-Triples splitter."""

import gzip
import datetime

import pytest

from mtw import splitter
from mtw.cli import main


def test_staged_output_uses_final_gzip_filename(tmp_path):
    source = tmp_path / "backup.nt"
    translation = f'<urn:s> <{splitter.mesht_prefix}label> "test"@en .\n'
    source.write_text(
        translation + '<urn:s> <urn:other> "excluded" .\n', encoding="utf-8"
    )
    splitter.getSubset(str(source), str(tmp_path / "trx"))

    target = next(tmp_path.glob("trx_*.nt.gz"))
    assert target.name == f"trx_{datetime.date.today().isoformat()}.nt.gz"
    archive = target.read_bytes()
    assert archive[:3] == b"\x1f\x8b\x08"
    assert archive[3] & 8  # The gzip header includes the original filename.
    assert archive[10:].split(b"\0", 1)[0].decode() == target.stem
    with gzip.open(target, "rt", encoding="utf-8") as stream:
        assert stream.read() == (
            "### MeSH translation dataset extracted from Fuseki backup dump ###\n"
            + translation
        )
    assert not list(tmp_path.glob("*.pending"))


@pytest.mark.parametrize("suffix", [".nq", ".nq.gz", ".NQ.GZ"])
@pytest.mark.parametrize("extract", [splitter.getSubset, splitter.getSubsetFrom])
def test_nquads_rejected_before_output_creation(tmp_path, suffix, extract):
    source = tmp_path / f"backup{suffix}"
    source.touch()
    with pytest.raises(ValueError, match="N-Quads input is not supported"):
        extract(str(source), str(tmp_path / "translation"))
    assert list(tmp_path.iterdir()) == [source]


def test_cli_rejects_empty_nquads_without_output(
    tmp_path, monkeypatch, isolated_tool_log
):
    source = tmp_path / "backup.nq.gz"
    source.touch()
    monkeypatch.setattr(
        "sys.argv",
        ["mtw", "tools", "nt2trx", str(source), "--out", str(tmp_path / "trx")],
    )
    assert main() == 1
    assert not list(tmp_path.glob("trx*"))


@pytest.mark.parametrize("compressed", [False, True])
def test_ntriples_translation_extraction(tmp_path, compressed):
    source = tmp_path / ("backup.nt.gz" if compressed else "backup.nt")
    translation = f'<urn:s> <{splitter.mesht_prefix}label> "test"@en .\n'
    content = translation + '<urn:s> <urn:other> "excluded" .\n'
    if compressed:
        with gzip.open(source, "wt", encoding="utf-8") as stream:
            stream.write(content)
    else:
        source.write_text(content, encoding="utf-8")
    target = tmp_path / "translation.nt.gz"
    result = splitter.getSubsetFrom(str(source), str(target))
    assert result["triplesFound"] == 1
    with gzip.open(target, "rt", encoding="utf-8") as stream:
        assert stream.read() == translation
