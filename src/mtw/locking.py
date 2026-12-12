"""Non-blocking operating-system locks for local database storage."""

from contextlib import contextmanager
import os
from pathlib import Path
from typing import Iterator


@contextmanager
def exclusive(path: Path) -> Iterator[None]:
    """Hold a persistent lock file. Never unlink it and create competing inodes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            if not path.stat().st_size:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def maintenance(instance: Path) -> Iterator[None]:
    """Expose the existing application maintenance flag during offline operations."""
    with exclusive(instance / ".setup.lock"):
        flag = instance / "temp/_lockdb.lock"
        flag.parent.mkdir(parents=True, exist_ok=True)
        # A stale application flag requires operator review; do not remove it.
        with flag.open("x", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
        try:
            yield
        finally:
            flag.unlink()
