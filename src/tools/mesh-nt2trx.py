"""Compatibility entrypoint for the MTW translation splitter."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mtw.splitter import main, getSubsetFrom  # noqa: E402,F401

if __name__ == "__main__":
    main()
