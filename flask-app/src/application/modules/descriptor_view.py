"""Build the structured descriptor view from SPARQL JSON bindings."""

import json
import re
from textwrap import wrap

from flask import current_app as app


def _scalar(value: str | None) -> str:
    """Encode a string or null as a safe YAML scalar."""
    if value is None:
        return "null"
    if (
        value == value.strip()
        and re.fullmatch(r"[^\W\d_][\w .()/+-]*", value)
        and value.lower()
        not in {
            "null",
            "true",
            "false",
            "yes",
            "no",
            "on",
            "off",
            "y",
            "n",
        }
    ):
        return value
    return json.dumps(value)


def _note(lines: list[str], language: str, text: str | None) -> None:
    """Append a folded note when folding preserves the original text."""
    if (
        text
        and text == " ".join(text.split())
        and all(char.isprintable() for char in text)
    ):
        lines.append(f"    {language}: >-")
        lines.extend(
            "      " + line
            for line in wrap(
                text, width=70, break_long_words=False, break_on_hyphens=False
            )
        )
    else:
        lines.append(f"    {language}: {_scalar(text)}")


def parse_adview(data: dict) -> str | None:
    """Return the descriptor hierarchy as YAML, grouped by concept URI.

    Collect preferred labels and synonyms separately for each language.
    If a scalar has multiple values, use the first value in query order.
    """
    rows = data["results"]["bindings"]
    if not rows:
        return None

    target_lang = app.config["TARGET_LANG"]

    def value(row: dict, key: str) -> str | None:
        return row.get(key, {}).get("value")

    concepts = {}
    terms = {}
    for row in rows:
        concept_id = value(row, "concept")
        concept = concepts.setdefault(
            concept_id,
            {
                "id": concept_id,
                "preferred": value(row, "conceptPreferred") in {"true", "1"},
                "scopeNote": {
                    "en": value(row, "scopeEn"),
                    target_lang: value(row, "scopeTarget"),
                },
                "terms": [],
            },
        )
        term_id = value(row, "term")
        if term_id is None:
            continue
        key = (concept_id, term_id)
        if key not in terms:
            terms[key] = {
                "id": term_id,
                "preferred": value(row, "termPreferred") in {"true", "1"},
                "en": value(row, "labelEn"),
                target_lang: value(row, "labelTarget"),
            }
            concept["terms"].append(terms[key])

    for concept in concepts.values():
        concept["terms"].sort(key=lambda term: (not term["preferred"], term["id"]))
    lines = [
        "descriptor:",
        "  id: " + _scalar(value(rows[0], "descriptor").rsplit("/", 1)[-1]),
        "  preferredConceptId: " + _scalar(value(rows[0], "preferredConcept")),
        "  annotation:",
    ]
    _note(lines, "en", value(rows[0], "annotationEn"))
    lines.extend(["", "concepts:"])
    for concept in sorted(
        concepts.values(), key=lambda item: (not item["preferred"], item["id"])
    ):
        lines.extend(
            [
                "  - id: " + _scalar(concept["id"]),
                "    preferredConcept: " + str(concept["preferred"]).lower(),
                "",
                "    preferredTerm:",
            ]
        )
        for language in ("en", target_lang):
            preferred = next(
                (
                    term[language]
                    for term in concept["terms"]
                    if term["preferred"] and term[language] is not None
                ),
                None,
            )
            lines.append(f"      {language}: {_scalar(preferred)}")
        lines.extend(["", "    nonPreferredTerms:"])
        for language in ("en", target_lang):
            labels = dict.fromkeys(
                term[language]
                for term in concept["terms"]
                if not term["preferred"] and term[language] is not None
            )
            lines.append(f"      {language}:" + ("" if labels else " []"))
            lines.extend("        - " + _scalar(label) for label in labels)
        lines.extend(["", "    scopeNote:"])
        for language in ("en", target_lang):
            # Notes use the indentation of the containing concept.
            note_lines = []
            _note(note_lines, language, concept["scopeNote"][language])
            lines.extend("  " + line for line in note_lines)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
