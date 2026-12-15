import gzip
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from shared.utils import writeJsonFile
from worker.services import exportCsvFile


@pytest.mark.parametrize("compressed", [True, False])
def test_failed_json_preserves_published_file(tmp_path, compressed):
    path = tmp_path / "result.json"
    target = tmp_path / "result.json.gz" if compressed else path
    writeJsonFile(path, {"version": 1}, comp=compressed)
    previous = target.read_bytes()
    with pytest.raises(TypeError):
        writeJsonFile(path, {"invalid": object()}, comp=compressed)
    assert target.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [target]


def test_conversion_failure_preserves_previous_export(tmp_path):
    source = tmp_path / "input.tsv"
    source.write_text("header\nshort\n")
    target = tmp_path / "output.tsv.gz"
    target.write_bytes(gzip.compress(b"complete"))
    with pytest.raises(IndexError):
        exportCsvFile("umls", source, tmp_path / "output.tsv")
    assert gzip.decompress(target.read_bytes()) == b"complete"


def test_readers_see_only_completed_files(tmp_path):
    from mtw.files import staged

    target = tmp_path / "result"
    target.write_bytes(b"old")
    ready, resume = Event(), Event()

    def publish():
        with staged(target) as pending:
            pending.write_bytes(b"partial")
            ready.set()
            assert resume.wait(5)
            pending.write_bytes(b"complete")

    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(publish)
        try:
            assert ready.wait(5)
            assert target.read_bytes() == b"old"
        finally:
            resume.set()
        task.result()
    assert target.read_bytes() == b"complete"
