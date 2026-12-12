"""Compatibility adapter for the former Docker RDF management script."""

import sys
from mtw.cli import main

if __name__ == "__main__":
    arguments = sys.argv[1:]
    command = (
        arguments.pop(0) if arguments and not arguments[0].startswith("-") else None
    )
    raise SystemExit(
        main(
            (
                ["backup"]
                if command == "backup"
                else ["rdf", command] if command else ["rdf"]
            )
            + arguments
        )
    )
