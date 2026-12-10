"""Run modal regressions with Node and elements from the rendered templates."""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[3]


class ModalElements(HTMLParser):
    """Collect actual modal element identifiers for the JavaScript harness."""

    def __init__(self) -> None:
        super().__init__()
        self.elements = {}
        self.stack = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if "id" in attributes:
            parent = next((item[1] for item in reversed(self.stack) if item[1]), None)
            self.elements[attributes["id"]] = {
                "tag": tag,
                "attrs": attributes,
                "parent": parent,
            }
        if tag not in {"input", "br", "hr", "img", "meta", "link"}:
            self.stack.append((tag, attributes.get("id")))

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break


@pytest.mark.parametrize(
    "scenario",
    ["audit", "viewer", "notes", "scope", "rejection", "missing-rejection"],
)
def test_modal_regressions(scenario):
    node = shutil.which("node")
    assert node, "Node.js is required for JavaScript regression tests"
    parser = ModalElements()
    app = Flask(__name__, template_folder=str(ROOT / "src/application/templates"))
    for endpoint in ("update_audit", "update_note", "update_scopenote", "search"):
        app.add_url_rule(f"/{endpoint}/", endpoint=endpoint)
    with app.test_request_context():
        for name in ("update-audit", "edit-note", "edit-scopenote"):
            template = app.jinja_env.get_template(f"modals/{name}.html")
            parser.feed(
                template.render(
                    session={"ugroup": "viewer" if scenario == "viewer" else "editor"},
                    descriptor={"labels": {"en": "Descriptor"}},
                    dui="D000001",
                    isDbLocked=lambda: False,
                    csrf_token=lambda: "test-token",
                )
            )
    result = subprocess.run(
        [node, str(Path(__file__).with_name("javascript_regressions.js"))],
        input=json.dumps(
            {
                "elements": parser.elements,
                "scenario": scenario,
                "script": str(ROOT / "src/application/static/js/custom.js"),
            }
        ),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
