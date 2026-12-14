"""Run Jena without shell expansion and retain locks until children exit."""

from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
from typing import Iterator


@contextmanager
def child(command: list[str], **kwargs) -> Iterator[subprocess.Popen]:
    """Forward termination and reap a child before the caller releases its locks."""

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        with subprocess.Popen(command, **kwargs) as process:
            try:
                yield process
            finally:
                if process.poll() is None:
                    if os.name == "nt":
                        try:
                            process.send_signal(signal.CTRL_BREAK_EVENT)
                        except OSError:
                            process.terminate()
                    else:
                        process.terminate()
                    try:
                        process.wait(timeout=45)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    finally:
        signal.signal(signal.SIGTERM, previous)


def java_command(
    tool: str, java: str, jena_home: Path, java_options: tuple[str, ...] = ()
) -> list[str]:
    """Use Java classes directly, including on Windows without batch launchers."""
    classes = {
        "riot": "riotcmd.riot",
        "tdb2.tdbloader": "tdb2.tdbloader",
        "tdb2.tdbdump": "tdb2.tdbdump",
        "tdb2.tdbquery": "tdb2.tdbquery",
    }
    command = [java, *java_options]
    if tool == "java":
        return command
    if not (jena_home / "lib").is_dir():
        raise ValueError("Set --jena-home to an installed Apache Jena directory")
    return [*command, "-cp", str(jena_home / "lib/*"), classes[tool]]
