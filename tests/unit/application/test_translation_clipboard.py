"""Verify safe prompt embedding and clipboard feedback without external services."""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from flask import Flask, render_template

from shared.resources import register_shared_templates

ROOT = Path(__file__).resolve().parents[3]


class PromptElements(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.payload = ""
        self.in_payload = False
        self.disabled = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if attributes.get("id") == "copy-translation-prompt":
            self.disabled = "disabled" in attributes
        if attributes.get("id") == "translation-prompt":
            self.in_payload = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_payload = False

    def handle_data(self, data: str) -> None:
        if self.in_payload:
            self.payload += data


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize(
    ("language_code", "language"),
    [("cs", "Czech"), ("fr", "French"), ("de", "German")],
)
def test_prompt_embedding(available, language_code, language):
    app = Flask(__name__, template_folder=str(ROOT / "src/application/templates"))
    register_shared_templates(app)
    app.config["TARGET_LANG"] = language_code
    app.config["AUT_LINK"] = "https://example.org/authority/%s/view"
    app.config["MESH_BROWSER_LINK"] = "https://meshb.nlm.nih.gov/record/ui?ui=%s"
    for endpoint in ("compare",):
        app.add_url_rule(f"/{endpoint}/", endpoint=endpoint)
    record = '</script><img src=x onerror=alert(1)> & "žluťoučký"\nNext line'
    label = '</script><svg onload=alert(2)> & "Heart Diseases"'
    with app.test_request_context():
        prompt = (
            render_template(
                "prompt_trx.txt",
                adview=record,
                descriptor={"labels": {"en": label}},
            )
            if available
            else None
        )
        html = render_template(
            "snips/tree-view.html",
            dui="D000001",
            tree={"results": {"bindings": []}},
            translation_prompt=prompt,
        )
    elements = PromptElements()
    elements.feed(html)
    assert elements.disabled is not available
    assert "<img" not in html
    assert "<svg" not in html
    assert 'href="https://example.org/authority/D000001/view"' in html
    assert 'href="https://meshb.nlm.nih.gov/record/ui?ui=D000001"' in html
    if available:
        assert json.loads(elements.payload) == prompt
        assert record in json.loads(elements.payload)
        assert f"Write the entire response in {language} language:" in json.loads(
            elements.payload
        )
        assert f"MeSH - {label}" in json.loads(elements.payload)
    else:
        assert elements.payload == ""


@pytest.mark.parametrize("mode", ["success", "denied", "unavailable"])
def test_clipboard_feedback(mode):
    node = shutil.which("node")
    assert node, "Node.js is required for JavaScript regression tests"
    result = subprocess.run(
        [
            node,
            str(Path(__file__).with_name("translation_clipboard.js")),
            str(ROOT / "src/application/static/js/custom.js"),
            mode,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
