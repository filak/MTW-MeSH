"""Allow python -m mtw as well as the installed mtw entrypoint."""

from mtw.cli import main

raise SystemExit(main())
