"""Verify target language selection in the translation prompt."""

import pytest
from flask import Flask, render_template

from shared.resources import register_shared_templates


@pytest.mark.parametrize(
    ("language_code", "language"),
    [
        ("cs", "Czech"),
        ("fr", "French"),
        ("de", "German"),
        ("it", "Italian"),
        ("no", "Norwegian"),
        ("pt", "Portuguese"),
        ("hr", "Croatian"),
        ("es", "Spanish"),
    ],
)
def test_translation_prompt_uses_configured_language(language_code, language):
    app = Flask(__name__)
    register_shared_templates(app)
    app.config["TARGET_LANG"] = language_code
    descriptor = {"labels": {"en": "Heart Diseases"}}

    with app.app_context():
        prompt = render_template(
            "prompt_trx.html", adview="Record D000001", descriptor=descriptor
        )
        empty_prompt = render_template("prompt_trx.html", descriptor=descriptor)

    assert "MeSH - Heart Diseases" in prompt
    assert "MeSH - Heart Diseases" in empty_prompt
    assert f"Write the entire response in {language} language:" in prompt
    assert f"REVIEW OF EXISTING {language.upper()} CONTENT" in prompt
    assert f"Source: [direct {language} sources links where applicable]" in prompt
    assert "Record D000001" in prompt
    assert "INPUT RECORD" in empty_prompt
    for other_language in {
        "Czech",
        "French",
        "German",
        "Italian",
        "Norwegian",
        "Portuguese",
        "Croatian",
        "Spanish",
    } - {language}:
        assert other_language not in prompt
    assert "{{" not in prompt
