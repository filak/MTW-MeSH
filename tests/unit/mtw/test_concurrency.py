"""Exercise actual handles. Never fork a parent's open file descriptions."""

from concurrent.futures import ThreadPoolExecutor
import multiprocessing
import time

import pytest

from mtw import locking


def _owner(path, ready):
    with locking.exclusive(path):
        ready.set()
        time.sleep(60)


def test_thread_and_exception(tmp_path):
    path = tmp_path / "_stats.lock"
    with ThreadPoolExecutor(1) as pool:
        with pytest.raises(RuntimeError), locking.exclusive(path):
            assert pool.submit(locking.busy, path).result(timeout=5)
            assert locking.busy(path)
            raise RuntimeError("interrupted")
        assert path.exists() and not pool.submit(locking.busy, path).result(timeout=5)


@pytest.mark.parametrize(
    "name", ["_stats.lock", "_cpid.lock", "_proposal_test.lock", "_concept_test.lock"]
)
def test_killed_owner(tmp_path, name):
    path = tmp_path / name
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    child = ctx.Process(target=_owner, args=(path, ready))
    child.start()
    try:
        assert ready.wait(15)
        assert locking.busy(path)
    finally:
        child.kill()
        child.join(10)
    assert child.exitcode
    assert path.exists() and not locking.busy(path)


def test_maintenance_gate(tmp_path):
    path = tmp_path / "_maintenance.lock"
    with locking.shared(path), locking.shared(path):
        assert locking.busy(path)
    with locking.exclusive(path):
        with pytest.raises(locking.LockBusy), locking.shared(path):
            pytest.fail("maintenance must exclude writers")
    assert not locking.busy(path)


def test_storage_failure_is_not_contention(tmp_path):
    with pytest.raises(OSError) as exc:
        locking.busy(tmp_path)
    assert not isinstance(exc.value, locking.LockBusy)
