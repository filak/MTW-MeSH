"""Compatibility entrypoint for the MTW worker process."""

from mtw.cli import legacy_server


def start() -> int:
    return legacy_server("worker")


if __name__ == "__main__":
    raise SystemExit(start())
