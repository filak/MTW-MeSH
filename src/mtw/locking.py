"""Non-blocking operating-system locks for local database storage."""

from contextlib import ExitStack, contextmanager
import errno
import os
from pathlib import Path
import time
from typing import Iterator


class LockBusy(BlockingIOError):
    """Another handle owns an incompatible lock."""


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class _Overlapped(ctypes.Structure):
        _fields_ = [
            ("internal", ctypes.c_size_t),
            ("internal_high", ctypes.c_size_t),
            ("offset", wintypes.DWORD),
            ("offset_high", wintypes.DWORD),
            ("event", wintypes.HANDLE),
        ]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _lock = _kernel.LockFileEx
    _lock.argtypes = [
        wintypes.HANDLE,
        *([wintypes.DWORD] * 4),
        ctypes.POINTER(_Overlapped),
    ]
    _unlock = _kernel.UnlockFileEx
    _unlock.argtypes = [
        wintypes.HANDLE,
        *([wintypes.DWORD] * 3),
        ctypes.POINTER(_Overlapped),
    ]

    @contextmanager
    def _hold(fd: int, read: bool) -> Iterator[None]:
        # Lock byte zero even for empty files. The CRT cannot request shared locks.
        handle = msvcrt.get_osfhandle(fd)
        offset = _Overlapped()
        flags = 1 if read else 3  # FAIL_IMMEDIATELY, optionally EXCLUSIVE_LOCK
        if not _lock(handle, flags, 0, 1, 0, offset):
            error = ctypes.get_last_error()
            if error == 33:  # ERROR_LOCK_VIOLATION
                raise LockBusy(errno.EAGAIN, "Lock busy")
            raise ctypes.WinError(error)
        try:
            yield
        finally:
            if not _unlock(handle, 0, 1, 0, offset):
                raise ctypes.WinError(ctypes.get_last_error())

else:
    import fcntl

    @contextmanager
    def _hold(fd: int, read: bool) -> Iterator[None]:
        mode = fcntl.LOCK_SH if read else fcntl.LOCK_EX
        try:
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LockBusy(*exc.args) from exc
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def exclusive(path: Path) -> Iterator[None]:
    """Never unlink a mutex file. All contenders must open the same inode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream, _hold(stream.fileno(), False):
        yield


@contextmanager
def shared(path: Path) -> Iterator[None]:
    """Allow concurrent edits while excluding maintenance transitions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream, _hold(stream.fileno(), True):
        yield


def busy(path: Path) -> bool:
    """Probe only. Writers must still acquire ownership."""
    try:
        with exclusive(path):
            return False
    except LockBusy:
        return True


@contextmanager
def serialized(path: Path, timeout: float = 3) -> Iterator[None]:
    """Bound retries for short cache and session storage operations only."""
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive(path))
                break
            except LockBusy:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        yield


@contextmanager
def maintenance(instance: Path) -> Iterator[None]:
    """Expose the existing application maintenance flag during offline operations."""
    with (
        exclusive(instance / ".setup.lock"),
        exclusive(instance / "temp/_maintenance.lock"),
    ):
        flag = instance / "temp/_lockdb.lock"
        flag.parent.mkdir(parents=True, exist_ok=True)
        # A stale application flag requires operator review; do not remove it.
        with flag.open("x", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
        try:
            yield
        finally:
            flag.unlink()
