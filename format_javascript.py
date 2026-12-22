"""Format project-owned JavaScript with the Python jsbeautifier package."""

import argparse
import json
from pathlib import Path

import jsbeautifier

ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Report formatting changes without writing files.",
    )
    args = parser.parse_args()
    options = jsbeautifier.default_options()
    for name, value in json.loads(
        (ROOT / ".jsbeautifyrc").read_text(encoding="utf-8")
    ).items():
        setattr(options, name, value)

    changed = False
    paths = [ROOT / "src/application/static/js/custom.js"]
    paths.extend((ROOT / "tests/unit/application").glob("*.js"))
    for path in sorted(paths):
        source = path.read_text(encoding="utf-8")
        formatted = jsbeautifier.beautify(source, options)
        # Wrapped template expressions settle their indentation on a second pass.
        formatted = jsbeautifier.beautify(formatted, options)
        if source == formatted:
            continue
        changed = True
        action = "Would format" if args.check else "Formatted"
        print(f"{action} {path.relative_to(ROOT)}")
        if not args.check:
            path.write_text(formatted, encoding="utf-8", newline="\n")
    return int(args.check and changed)


if __name__ == "__main__":
    raise SystemExit(main())
