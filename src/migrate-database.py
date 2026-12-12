"""Compatibility entrypoint for MTW database administration."""

from mtw.cli import legacy_database

if __name__ == "__main__":
    legacy_database("migrate")
