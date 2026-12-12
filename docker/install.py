"""Compatibility adapter for the former Docker installation script."""

import sys
from mtw.cli import main

if __name__ == "__main__":
    arguments = sys.argv[1:]
    command = (
        arguments.pop(0) if arguments and not arguments[0].startswith("-") else None
    )
    aliases = {"web": "app", "web-health": "app-health"}
    command = aliases.get(command, command)
    prefix = (
        [command]
        if command in {"app", "worker", "app-health", "worker-health"}
        else ["instance", command] if command else ["instance"]
    )
    raise SystemExit(main(prefix + arguments))
