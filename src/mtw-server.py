"""Compatibility entrypoint for the MTW app process."""

from mtw.cli import legacy_server


def start() -> int:
    return legacy_server("app")


if __name__ == "__main__":
    raise SystemExit(start())
