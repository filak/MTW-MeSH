"""Publish complete local files without exposing intermediate contents."""

from contextlib import contextmanager
import os
from pathlib import Path
import stat
import tempfile
import time
from typing import Iterator


def replace(source: Path, target: Path) -> None:
    """Retry transient Windows sharing violations while a reader has the file open."""
    for attempt in range(6):
        try:
            os.replace(source, target)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 5:
                raise
            time.sleep(0.01 * 2**attempt)


@contextmanager
def staged(target: Path) -> Iterator[Path]:
    """Close all writers before leaving the context, including compression streams."""
    target = Path(target)
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".mtw-", suffix=".pending", delete=False
    ) as stream:
        pending = Path(stream.name)
    try:
        yield pending
        if target.is_file() and os.name != "nt":
            pending.chmod(stat.S_IMODE(target.stat().st_mode))
        replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)
