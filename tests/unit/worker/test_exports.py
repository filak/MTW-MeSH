"""Preserve RDF literal contents and MARC related-record fields in exports."""

import csv
import gzip

import pytest
from flask import Flask

from worker import services


@pytest.mark.parametrize(
    "export,width,delimiter",
    [
        ("umls", 7, "\t"),
        ("umls_all", 7, "\t"),
        ("umls_raw", 7, "\t"),
        ("training_base", 10, ","),
        ("training_notes", 6, ","),
    ],
)
@pytest.mark.parametrize("compressed", [False, True])
def test_export_preserves_literal_contents(
    tmp_path, export, width, delimiter, compressed
):
    app = Flask(__name__)
    app.config.update(TARGET_LANG="cs", CHAR_NORM_MAP=[("á", "a")])
    # Encode the full RDF literals, including escapes, as SPARQL TSV fields.
    fields = [
        '"user@engineering.example and user@cs.example"@en',
        '"embedded ^^xsd:boolean stays"@cs',
        r'"C:\\folder\\file and \"quoted\""@en',
        r'"tab\tand line\nnext"@cs',
        '""',
        '"česká"^^<http://www.w3.org/2001/XMLSchema#string>',
    ] + ['"extra"'] * (width - 6)
    source = tmp_path / ("input.tsv.gz" if compressed else "input.tsv")
    text = "\t".join(["?status", "?tstatus"] + [f"?v{i}" for i in range(width)])
    text += "\n" + "\t".join(["true", "true"] + fields) + "\n"
    if compressed:
        with gzip.open(source, "wt", encoding="utf-8") as stream:
            stream.write(text)
    else:
        source.write_text(text, encoding="utf-8")
    output = tmp_path / "export"
    with app.app_context():
        services.exportCsvFile(
            export, source, output, ext_out="csv" if delimiter == "," else "tsv"
        )
    with gzip.open(str(output) + ".gz", "rt", encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream, delimiter=delimiter))
    expected = [
        "user@engineering.example and user@cs.example",
        "embedded ^^xsd:boolean stays",
        'C:\\folder\\file and "quoted"',
        "tab\tand line\nnext",
        "",
        "česká" if export == "umls_raw" else "česka",
    ] + ["extra"] * (width - 6)
    if export in ("umls_all", "umls_raw"):
        expected = ["true", "true"] + expected
    assert len(rows[0]) == len(expected)
    assert rows[1:] == [expected]


@pytest.mark.parametrize(
    "export", ["umls", "umls_all", "umls_raw", "training_base", "training_notes"]
)
@pytest.mark.parametrize(
    "false_term",
    [
        "false",
        '"false"^^xsd:boolean',
        '"false"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        "false^^xsd:boolean",
    ],
)
def test_export_filters_inactive_terms(tmp_path, export, false_term):
    app = Flask(__name__)
    app.config.update(TARGET_LANG="cs", CHAR_NORM_MAP=[])
    source = tmp_path / "input.tsv"
    source.write_text(
        "?status\t?tstatus\t?label\ntrue\t" + false_term + '\t"inactive"@en\n',
        encoding="utf-8",
    )
    output = tmp_path / "export"
    with app.app_context():
        services.exportCsvFile(export, source, output)
    with gzip.open(str(output) + ".gz", "rt", encoding="utf-8") as stream:
        assert len(list(csv.reader(stream, delimiter="\t"))) == 1


def test_legacy_boolean_suffix_does_not_change_plain_text():
    assert services.clearQuotes(["false^^xsd:boolean", "text^^xsd:boolean"]) == [
        "false",
        "text^^xsd:boolean",
    ]


@pytest.mark.parametrize("related_id", ["Q000002", "D000002"])
@pytest.mark.parametrize(
    "record,expected_label",
    [
        ({"eng": "English related"}, "English related"),
        (
            {"eng": "English related", "trx": "Translated related", "active": True},
            "Translated related",
        ),
        ({"eng": "Inactive related", "active": False}, None),
        (None, None),
    ],
)
def test_marc_related_records(related_id, record, expected_label):
    app = Flask(__name__)
    app.config.update(TARGET_LANG="fr", MARC_CATCODE="TEST", MARC_MESHCODE="testmesh")
    descriptors = {}
    qualifiers = {}
    if record is not None:
        records = qualifiers if related_id.startswith("Q") else descriptors
        records[related_id] = record
    item = {"dc": "1", "eng": "Main heading", "rtd": [related_id]}

    with app.app_context():
        fields = services.getMarcFields(
            "D000001", item, descriptors, qualifiers, {}, {}
        )

    related_fields = [line for line in fields.splitlines() if line.startswith("=5")]
    if expected_label is None:
        assert related_fields == []
    else:
        assert related_fields == [f"=550    $wi$a{expected_label}$iRT$7{related_id}"]
