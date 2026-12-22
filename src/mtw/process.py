"""Run Jena without shell expansion and retain locks until children exit."""

from collections.abc import Callable
from contextlib import AbstractContextManager, contextmanager
import gzip
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
from typing import Iterator


def java_runtime(
    selected: str | None = None, options: str | None = None
) -> tuple[str, tuple[str, ...]]:
    """Resolve Java without reading instance settings or invoking a shell."""
    java = selected or os.getenv("MTW_JAVA")
    if not java:
        java_home = os.getenv("JAVA_HOME")
        java = (
            str(Path(java_home) / "bin" / ("java.exe" if os.name == "nt" else "java"))
            if java_home
            else "java"
        )
    if "/" in java or "\\" in java:
        java = str(Path(java).resolve())
    try:
        return java, tuple(shlex.split(options or ""))
    except ValueError as error:
        raise ValueError(f"Invalid JAVA_OPTIONS/--java-options: {error}") from error


def gzip_output(
    command: list[str],
    target: Path,
    launch: Callable[..., AbstractContextManager[subprocess.Popen]],
) -> None:
    """Stream child output to an exclusive gzip file and remove failed output."""
    with target.open("xb") as raw:
        try:
            with launch(command, stdout=subprocess.PIPE) as process:
                with gzip.GzipFile(fileobj=raw, mode="wb") as output:
                    shutil.copyfileobj(process.stdout, output)
                if process.wait():
                    raise subprocess.CalledProcessError(process.returncode, command)
        except BaseException:
            raw.close()
            target.unlink()
            raise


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
