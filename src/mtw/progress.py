"""Console and log activity reports for long management operations."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from threading import Event, Thread
from time import monotonic

INTERVAL_SECONDS = 30.0


@contextmanager
def progress(logger: logging.Logger, label: str) -> Iterator[None]:
    """Report phase boundaries and activity while the calling thread is busy."""
    started = monotonic()
    stopped = Event()
    logger.info("%s started", label)

    def report() -> None:
        while not stopped.wait(INTERVAL_SECONDS):
            logger.info(
                "%s: still running (%.1f s elapsed)", label, monotonic() - started
            )

    reporter = Thread(target=report, name="mtw-progress", daemon=True)
    reporter.start()
    status, level = "completed", logging.INFO
    try:
        yield
    except BaseException as error:
        status = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        level = logging.WARNING if status == "interrupted" else logging.ERROR
        raise
    finally:
        stopped.set()
        reporter.join()
        logger.log(
            level, "%s %s (%.1f s elapsed)", label, status, monotonic() - started
        )
