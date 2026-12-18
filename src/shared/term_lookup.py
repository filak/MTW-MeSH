"""Rebuildable translation lookup, independent of Flask and management data."""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata
from uuid import uuid4

from jinja2 import Environment, FileSystemLoader
from mtw.files import staged
from mtw.locking import exclusive
from mtw.paths import data_directory
from shared.sparql_terms import FILTERS

VERSION = 2
FIELDS = ("group", "lang", "term", "concept", "descriptor", "label", "preferred")
DEFAULTS = {
    "SPARQL_DATASET": "mesh",
    "SOURCE_NS": "http://id.nlm.nih.gov/mesh/",
    "SOURCE_NS_VOCAB": "http://id.nlm.nih.gov/mesh/vocab#",
    "TRX_NS_VOCAB": "http://www.medvik.cz/schema/mesh/vocab/#",
}
RECOVERY = "Translation lookup is unavailable or stale. Stop services and run mtw rdf rebuild-lookup."


class LookupUnavailable(RuntimeError):
    """The lookup cannot safely authorize a translation edit."""


def comparison_key(text: str, normalization: Iterable[tuple[str, str]] = ()) -> str:
    """Use canonical Unicode, input whitespace rules, and accent-sensitive folding."""
    text = unicodedata.normalize("NFC", " ".join(text.split()))
    for source, target in normalization:
        text = text.replace(source, target)
    return unicodedata.normalize("NFC", text.casefold())


def _template_directory() -> Path:
    return (
        Path(sys.executable).resolve().parent / "templates"
        if getattr(sys, "frozen", False)
        else Path(__file__).parent / "templates"
    )


def render_query(
    config: Mapping, concepts: Iterable[str] | None = None, inactive: bool = False
) -> str:
    """Render the same translation selection for offline and online reads."""
    environment = Environment(loader=FileSystemLoader(_template_directory()))
    environment.filters.update(FILTERS)
    return environment.get_template("sparql/term_lookup.sparql").render(
        config=dict(DEFAULTS, **config), concepts=concepts, inactive=inactive
    )


def duplicate_analysis_query() -> str:
    """Read the packaged diagnostic SQL used by source and frozen installations."""
    return (_template_directory() / "sql/translation-duplicates.sql").read_text(
        encoding="utf-8"
    )


class TermLookup:
    """Open short-lived SQLite connections; callers lock complete edit sequences."""

    def __init__(self, instance: Path, config: Mapping) -> None:
        self.instance = Path(instance)
        self.config = dict(DEFAULTS, **config)
        if "TARGET_LANG" in self.config:
            self.config["TARGET_LANG"] = self.config["TARGET_LANG"].lower()
        dataset = self.config["SPARQL_DATASET"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", dataset):
            raise ValueError("Invalid SPARQL_DATASET for translation lookup")
        self.directory = data_directory(self.instance) / "lookups"
        self.path = self.directory / (dataset + ".sqlite3")
        self.state_path = self.directory / (dataset + ".json")
        self.lock_path = self.directory / (dataset + ".lock")
        self.identity = json.dumps(
            {
                key: self.config.get(key, "")
                for key in (*DEFAULTS, "TARGET_LANG", "TARGET_NS", "CHAR_NORM_MAP")
            },
            sort_keys=True,
        )

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Coordinate threads and processes without holding SQLite over HTTP."""
        with exclusive(self.lock_path):
            yield

    def invalidate(self, generation: str | None = None) -> str:
        """Persist an invalid generation before changing the underlying RDF."""
        self.directory.mkdir(parents=True, exist_ok=True)
        generation = generation or str(uuid4())
        self._state(generation, "building")
        return generation

    def _state(self, generation, status):
        with staged(self.state_path) as pending:
            pending.write_text(
                json.dumps(dict(generation=generation, status=status)), encoding="utf-8"
            )

    def _connect(self):
        if not self.path.is_file():
            raise LookupUnavailable(RECOVERY)
        connection = sqlite3.connect(self.path, timeout=3)
        connection.row_factory = sqlite3.Row
        return connection

    def _key(self, label):
        return comparison_key(label, self.config.get("CHAR_NORM_MAP", ()))

    def _rows(self, rows):
        for row in rows:
            if any(
                not isinstance(row.get(field), str) or not row[field]
                for field in FIELDS
            ):
                raise ValueError("Invalid translation lookup row")
            if row["group"] not in ("descriptors", "qualifiers") or row[
                "lang"
            ] != self.config.get("TARGET_LANG"):
                raise ValueError("Invalid translation lookup group or language")
            if row["preferred"] not in {"true", "false"}:
                raise ValueError("Invalid translation lookup preferred role")
            yield (*[row[field] for field in FIELDS], self._key(row["label"]))

    def rebuild(self, rows: Iterable[dict], generation: str | None = None) -> None:
        """Publish a complete replacement; retain the old file on build failure."""
        with self.locked():
            generation = self.invalidate(generation)
            with staged(self.path) as pending:
                with closing(sqlite3.connect(pending)) as connection, connection:
                    connection.executescript(
                        "CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL);"
                        'CREATE TABLE terms ("group" TEXT, lang TEXT, term TEXT, concept TEXT, '
                        "descriptor TEXT, label TEXT, preferred TEXT NOT NULL, key TEXT, "
                        'PRIMARY KEY ("group", lang, term, concept, descriptor, label));'
                        'CREATE INDEX terms_key ON terms ("group", lang, key);'
                        "CREATE INDEX terms_concept ON terms (concept);"
                        "CREATE INDEX terms_uri ON terms (term);"
                    )
                    connection.executemany(
                        "INSERT INTO metadata VALUES (?, ?)",
                        [
                            ("version", str(VERSION)),
                            ("identity", self.identity),
                            ("generation", generation),
                            ("pending", "[]"),
                        ],
                    )
                    connection.executemany(
                        "INSERT OR IGNORE INTO terms VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        self._rows(rows),
                    )
                    if (
                        connection.execute("PRAGMA integrity_check").fetchone()[0]
                        != "ok"
                    ):
                        raise ValueError("Translation lookup integrity check failed")
            self._state(generation, "ready")

    def require_ready(self) -> None:
        """Reject missing, incompatible, incomplete, or unsynchronized storage."""
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            with closing(self._connect()) as connection:
                metadata = dict(connection.execute("SELECT name, value FROM metadata"))
            if (
                state["status"] != "ready"
                or metadata["version"] != str(VERSION)
                or metadata["identity"] != self.identity
                or metadata["generation"] != state["generation"]
                or metadata["pending"] != "[]"
            ):
                raise LookupUnavailable(RECOVERY)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
            raise LookupUnavailable(RECOVERY) from error

    def conflicts(
        self, group: str, labels: Iterable[str], exclude: Iterable[str] = ()
    ) -> dict[str, list[dict]]:
        """Return indexed matches, excluding only term resources being replaced."""
        self.require_ready()
        excluded = set(exclude)
        result = {}
        with closing(self._connect()) as connection:
            for label in dict.fromkeys(labels):
                rows = [
                    dict(row)
                    for row in connection.execute(
                        'SELECT * FROM terms WHERE "group" = ? AND lang = ? AND key = ?',
                        (group, self.config.get("TARGET_LANG"), self._key(label)),
                    )
                    if row["term"] not in excluded
                ]
                if rows:
                    result[label] = rows
        return result

    def owners(self, terms: Iterable[str]) -> set[str]:
        """Include other concepts that share an edited term resource."""
        with closing(self._connect()) as connection:
            return {
                row[0]
                for term in set(terms)
                for row in connection.execute(
                    "SELECT DISTINCT concept FROM terms WHERE term = ?", (term,)
                )
            }

    def term_uris(self, concepts: Iterable[str]) -> set[str]:
        """Find resources affected by concept-wide deletion or restoration."""
        with closing(self._connect()) as connection:
            return {
                row[0]
                for concept in set(concepts)
                for row in connection.execute(
                    "SELECT DISTINCT term FROM terms WHERE concept = ?", (concept,)
                )
            }

    def duplicate_count(self) -> int:
        """Count existing duplicate keys without counting shared references twice."""
        self.require_ready()
        with closing(self._connect()) as connection:
            return connection.execute(
                'SELECT COUNT(*) FROM (SELECT 1 FROM terms GROUP BY "group", lang, key '
                "HAVING COUNT(DISTINCT term) > 1)"
            ).fetchone()[0]

    def write_duplicate_report(self) -> Path:
        """Publish a timestamped UTF-8 CSV without changing the lookup database."""
        with self.locked():
            self.require_ready()
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S_%fZ")
            report = self.directory / f"{self.path.stem}-duplicates_{stamp}.csv"
            if report.exists():
                raise FileExistsError(f"Duplicate report already exists: {report}")
            with closing(
                sqlite3.connect(
                    self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3
                )
            ) as connection:
                rows = connection.execute(duplicate_analysis_query())
                with staged(report) as pending:
                    with pending.open("w", encoding="utf-8-sig", newline="") as stream:
                        writer = csv.writer(stream)
                        writer.writerow([column[0] for column in rows.description])
                        writer.writerows(rows)
            return report

    def duplicate_rows(self) -> list[dict]:
        """Read duplicate details and preferred roles from a synchronized lookup."""
        with self.locked():
            self.require_ready()
            with closing(
                sqlite3.connect(
                    self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3
                )
            ) as connection:
                connection.row_factory = sqlite3.Row
                return [
                    dict(row) for row in connection.execute(duplicate_analysis_query())
                ]

    def groups(self, concepts: Iterable[str]) -> set[str]:
        """Find every uniqueness group affected by an edit."""
        with closing(self._connect()) as connection:
            return {
                row[0]
                for concept in set(concepts)
                for row in connection.execute(
                    'SELECT DISTINCT "group" FROM terms WHERE concept = ?', (concept,)
                )
            }

    def mark_dirty(self, concepts: Iterable[str]) -> None:
        """Commit recovery information before submitting the RDF mutation."""
        self.require_ready()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE metadata SET value = ? WHERE name = 'pending'",
                (json.dumps(sorted(set(concepts))),),
            )

    def replace_concepts(self, concepts: Iterable[str], rows: Iterable[dict]) -> None:
        """Refresh verified RDF state and clear recovery information atomically."""
        concepts = set(concepts)
        with closing(self._connect()) as connection, connection:
            connection.executemany(
                "DELETE FROM terms WHERE concept = ?",
                [(concept,) for concept in concepts],
            )
            for row in self._rows(rows):
                if row[3] not in concepts:
                    raise ValueError("Unexpected concept in translation lookup refresh")
                connection.execute(
                    "INSERT OR IGNORE INTO terms VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row
                )
            connection.execute(
                "UPDATE metadata SET value = '[]' WHERE name = 'pending'"
            )
