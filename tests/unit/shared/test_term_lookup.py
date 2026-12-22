"""Persistent translation lookup correctness and recovery."""

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

import pytest

from mtw.locking import LockBusy
from shared.term_lookup import LookupUnavailable, TermLookup, comparison_key


@pytest.fixture
def lookup(tmp_path):
    return TermLookup(tmp_path, {"TARGET_LANG": "cs", "SPARQL_DATASET": "mesh"})


def row(
    label="Biolink",
    group="descriptors",
    term="T1",
    concept="C1",
    descriptor="D1",
    preferred="false",
):
    return dict(
        group=group,
        lang="cs",
        term=term,
        concept=concept,
        descriptor=descriptor,
        label=label,
        preferred=preferred,
    )


def test_comparison_ignores_case_and_preserves_accents():
    assert comparison_key(" ŽLUČ ") == comparison_key("z\u030cluc\u030c")
    assert comparison_key("žluč") != comparison_key("zluc")


def test_rebuild_keeps_groups_and_all_existing_duplicates(lookup):
    lookup.rebuild([row(), row("biolink", term="T2"), row(group="qualifiers")])
    assert lookup.duplicate_count() == 1
    assert len(lookup.conflicts("descriptors", ["BIOLINK"])["BIOLINK"]) == 2
    assert len(lookup.conflicts("qualifiers", ["Biolink"])["Biolink"]) == 1
    lookup.rebuild([row("Protein")])
    assert lookup.conflicts("descriptors", ["Biolink"]) == {}
    assert lookup.conflicts("descriptors", ["protein"])


def test_exclude_only_replaced_term_uris(lookup):
    lookup.rebuild([row(), row("Protein", term="T2")])
    assert not lookup.conflicts("descriptors", ["Biolink"], exclude={"T1"})
    assert lookup.conflicts("descriptors", ["protein"], exclude={"T1"})


def test_dirty_state_survives_reopening_and_successful_refresh(lookup):
    lookup.rebuild([row(), row("Other", term="T2", concept="C2")])
    lookup.mark_dirty(["C1"])
    reopened = TermLookup(lookup.instance, lookup.config)
    with pytest.raises(LookupUnavailable, match="rebuild-lookup"):
        reopened.require_ready()
    lookup.replace_concepts(["C1"], [])
    reopened.require_ready()
    assert not reopened.conflicts("descriptors", ["Biolink"])
    assert reopened.conflicts("descriptors", ["Other"])


def test_failed_rebuild_never_publishes_partial_data(lookup):
    lookup.rebuild([row()])
    original = lookup.path.read_bytes()

    def broken():
        yield row("Protein")
        raise ValueError("Invalid query output")

    with pytest.raises(ValueError, match="Invalid query output"):
        lookup.rebuild(broken())
    assert lookup.path.read_bytes() == original
    with pytest.raises(LookupUnavailable):
        lookup.require_ready()


def test_generation_and_identity_mismatches_block_edits(lookup):
    lookup.rebuild([row()])
    state = json.loads(lookup.state_path.read_text(encoding="utf-8"))
    state["generation"] = "different"
    lookup.state_path.write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(LookupUnavailable):
        lookup.require_ready()
    lookup.rebuild([row()])
    wrong_language = TermLookup(lookup.instance, dict(lookup.config, TARGET_LANG="fr"))
    with pytest.raises(LookupUnavailable):
        wrong_language.require_ready()


def test_same_lock_is_shared_across_threads_and_lookup_instances(lookup):
    lookup.rebuild([])
    other = TermLookup(lookup.instance, lookup.config)

    def contender():
        with pytest.raises(LockBusy):
            with other.locked():
                pass

    with lookup.locked():
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(contender).result(timeout=5)


def test_duplicate_report_preserves_details_and_does_not_change_lookup(lookup):
    lookup.rebuild(
        [
            row("ŽLUČ"),
            row("žluč", term="T2"),
            row("Žluč", group="qualifiers"),
            row('A, "quoted"\nterm', term="T3", concept="C3"),
            row('a, "quoted" term', term="T4", concept="C4"),
        ]
    )
    before = lookup.path.read_bytes()
    report = lookup.write_duplicate_report()
    assert report.parent == lookup.directory
    assert re.fullmatch(
        r"mesh-duplicates_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_\d{6}Z\.csv", report.name
    )
    assert report.read_bytes().startswith(b"\xef\xbb\xbf")
    with report.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 4
    assert {item["label"] for item in rows} == {
        "ŽLUČ",
        "žluč",
        'A, "quoted"\nterm',
        'a, "quoted" term',
    }
    assert {item["record_group"] for item in rows} == {"descriptors"}
    assert all(item["term_count"] == "2" for item in rows)
    assert {item["term_uri"] for item in rows} == {"T1", "T2", "T3", "T4"}
    assert lookup.path.read_bytes() == before


def test_empty_duplicate_report_still_has_header(lookup):
    lookup.rebuild([row()])
    with lookup.write_duplicate_report().open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        reader = csv.DictReader(stream)
        assert "comparison_key" in reader.fieldnames
        assert list(reader) == []


def test_duplicate_rows_include_preferred_roles_without_changing_storage(lookup):
    lookup.rebuild(
        [
            row("adiuretin"),
            row(
                "Adiuretin", term="T2", concept="C2", descriptor="D2", preferred="true"
            ),
            row("adiuretin", concept="C3"),
            row("adiuretin", group="qualifiers", term="T3"),
        ]
    )
    before = lookup.path.read_bytes()
    rows = lookup.duplicate_rows()
    assert len(rows) == 3
    assert {item["comparison_key"] for item in rows} == {"adiuretin"}
    assert {item["term_count"] for item in rows} == {2}
    assert {item["record_group"] for item in rows} == {"descriptors"}
    assert {item["preferred"] for item in rows if item["term_uri"] == "T2"} == {"true"}
    assert {item["preferred"] for item in rows if item["term_uri"] == "T1"} == {"false"}
    assert lookup.path.read_bytes() == before
    lookup.mark_dirty(["C2"])
    lookup.replace_concepts(
        ["C2"],
        [
            row("Adiuretin", term="T2", concept="C2", descriptor="D2"),
        ],
    )
    assert {item["preferred"] for item in lookup.duplicate_rows()} == {"false"}


def test_duplicate_rows_reject_old_lookup_schema(lookup):
    lookup.rebuild([row()])
    with sqlite3.connect(lookup.path) as connection:
        connection.execute("UPDATE metadata SET value = '1' WHERE name = 'version'")
    with pytest.raises(LookupUnavailable, match="rebuild-lookup"):
        lookup.duplicate_rows()


def test_duplicate_report_never_overwrites_same_timestamp(lookup, monkeypatch):
    from shared import term_lookup

    fixed = datetime(2026, 12, 16, 12, 34, 56, 123456, tzinfo=timezone.utc)
    monkeypatch.setattr(term_lookup, "datetime", SimpleNamespace(now=lambda tz: fixed))
    lookup.rebuild([row()])
    report = lookup.write_duplicate_report()
    before = report.read_bytes()
    with pytest.raises(FileExistsError):
        lookup.write_duplicate_report()
    assert report.read_bytes() == before


def test_failed_duplicate_report_does_not_publish_partial_file(lookup, monkeypatch):
    from shared import term_lookup

    lookup.rebuild([row()])

    def fail(*args):
        raise OSError("Synthetic report write failure")

    monkeypatch.setattr(term_lookup.csv, "writer", fail)
    with pytest.raises(OSError, match="Synthetic report write failure"):
        lookup.write_duplicate_report()
    assert not list(lookup.directory.glob("*-duplicates_*.csv"))
    assert not list(lookup.directory.glob("*.pending"))
    lookup.require_ready()


def test_packaged_duplicate_query_matches_documented_query():
    from shared.term_lookup import duplicate_analysis_query

    documented = Path(__file__).resolve().parents[3] / "docs/translation-duplicates.sql"

    def sql(text):
        return " ".join(
            line.strip()
            for line in text.splitlines()
            if not line.lstrip().startswith("--")
        )

    assert sql(duplicate_analysis_query()) == sql(
        documented.read_text(encoding="utf-8")
    )


def test_frozen_duplicate_report_uses_bundled_query(lookup, tmp_path, monkeypatch):
    from shared import term_lookup

    query = term_lookup.duplicate_analysis_query()
    resource = tmp_path / "bundle/templates/sql/translation-duplicates.sql"
    resource.parent.mkdir(parents=True)
    resource.write_text(query, encoding="utf-8")
    monkeypatch.setattr(term_lookup.sys, "frozen", True, raising=False)
    monkeypatch.setattr(term_lookup.sys, "executable", str(tmp_path / "bundle/mtw.exe"))
    lookup.rebuild([row(), row("biolink", term="T2")])
    with lookup.write_duplicate_report().open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        assert len(list(csv.DictReader(stream))) == 2
