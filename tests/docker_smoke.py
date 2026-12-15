"""Run isolated Docker smoke tests after `docker compose build`.

Run explicitly with Python 3.12. This is not part of the unit suite.
Only temporary files and uniquely named test containers and volumes are used.
"""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import uuid

from application.modules.database_migrations import latest_revision

ROOT = Path(__file__).resolve().parents[1]
MESH = "http://id.nlm.nih.gov/mesh/"
VOCAB = MESH + "vocab#"
TRX = "http://www.medvik.cz/schema/mesh/vocab/#"


def main() -> None:
    """Verify clean, restore, update, locking, indexing, and persistence."""
    project = "mtw-mesh-test-" + uuid.uuid4().hex[:12]
    volumes = []
    with tempfile.TemporaryDirectory(prefix="mtw-mesh-test-") as temporary:
        root = Path(temporary)
        management = root / "management"
        management.mkdir()
        (root / "instance").mkdir()
        (root / "backups").mkdir()
        english = f'<{MESH}T1> <{VOCAB}prefLabel> "Original"@en .\n'
        translation = f'<{MESH}T1> <{TRX}prefLabel> "Preklad"@cs .\n'
        translation += f'<{MESH}Deleted> <{TRX}scopeNote> "Keep me"@cs .\n'
        (root / "english.nt").write_text(english, encoding="utf-8")
        (root / "new.nt").write_text(
            english.replace("Original", "Replacement"), encoding="utf-8"
        )
        (root / "backup.nt").write_text(english + translation, encoding="utf-8")
        (root / "translation.nt").write_text(translation, encoding="utf-8")
        (root / "backup.nq").write_text(
            english
            + translation
            + '<urn:example:subject> <urn:example:predicate> "named" <urn:example:graph> .\n',
            encoding="utf-8",
        )
        with closing(sqlite3.connect(root / "backup.db")) as connection, connection:
            connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
            connection.execute(
                "INSERT INTO alembic_version VALUES (?)", (latest_revision(),)
            )
            connection.execute("CREATE TABLE audit (id INTEGER, snapshot TEXT)")
            connection.execute("INSERT INTO audit VALUES (42, 'keep')")
        env = dict(os.environ)
        env.update(
            MTW_INPUT_DIR=root.as_posix(),
            MTW_MANAGEMENT_DIR=management.as_posix(),
            MTW_INSTANCE_DIR=(root / "instance").as_posix(),
            MTW_BACKUP_DIR=(root / "backups").as_posix(),
            MTW_FUSEKI_PORT="0",
        )
        base = ["docker", "compose", "--env-file", ".env.example", "-p", project]

        def compose(*args: str, success: bool = True) -> str:
            result = subprocess.run(
                [*base, *args],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
            )
            if (result.returncode == 0) != success:
                raise AssertionError(result.stdout + result.stderr)
            return result.stdout

        def query(text: str) -> dict:
            return json.loads(
                compose(
                    "exec",
                    "-T",
                    "fuseki",
                    "curl",
                    "--fail",
                    "--silent",
                    "--data-urlencode",
                    "query=" + text,
                    "-H",
                    "Accept: application/sparql-results+json",
                    "http://localhost:3030/mesh/query",
                )
            )

        def ask(pattern: str) -> bool:
            return query("ASK { " + pattern + " }")["boolean"]

        try:
            for operation in ("clean", "restore", "update", "update-export"):
                volume = project + "-" + operation
                volumes.append(volume)
                env["MTW_DATA_VOLUME"] = volume
                if operation == "clean":
                    compose("run", "--rm", "mtw", "instance", "prepare")
                compose("run", "--rm", "mtw", "rdf", "serve", success=False)
                if operation == "clean":
                    args = [
                        "clean",
                        "--target-year",
                        "2026",
                        "--mesh",
                        "/input/english.nt",
                    ]
                elif operation == "restore":
                    args = [
                        "restore",
                        "--backup",
                        "/input/backup.nq",
                        "--management-db",
                        "/input/backup.db",
                        "--management-name",
                        "restored.db",
                    ]
                else:
                    args = [
                        "update",
                        "--target-year",
                        "2027",
                        "--mesh",
                        "/input/new.nt",
                    ]
                    if operation == "update":
                        args += ["--backup", "/input/backup.nt"]
                    else:
                        args += ["--translations", "/input/translation.nt"]
                compose("run", "--rm", "mtw", "rdf", *args)
                compose("run", "--rm", "mtw", "rdf", *args, success=False)
                compose("up", "-d", "--wait", "--wait-timeout", "60", "fuseki")
                label = "Replacement" if operation.startswith("update") else "Original"
                assert ask(f'<{MESH}T1> <{VOCAB}prefLabel> "{label}"@en')
                assert ask(f'<{MESH}T1> <{TRX}prefLabel> "Preklad"@cs') == (
                    operation != "clean"
                )
                assert ask(
                    "?s <http://jena.apache.org/text#query> "
                    f'(<{TRX}queryDef> "{label}" "lang:en")'
                )
                if operation != "clean":
                    assert ask(
                        "?s <http://jena.apache.org/text#query> "
                        f'(<{TRX}queryDef> "Preklad" "lang:cs")'
                    )
                if operation == "restore":
                    assert ask(
                        'GRAPH <urn:example:graph> { <urn:example:subject> <urn:example:predicate> "named" }'
                    )
                    with closing(
                        sqlite3.connect(management / "restored.db")
                    ) as connection:
                        assert connection.execute("SELECT * FROM audit").fetchall() == [
                            (42, "keep")
                        ]
                if operation.startswith("update"):
                    report = compose(
                        "exec",
                        "-T",
                        "fuseki",
                        "cat",
                        "/data/databases/mesh/missing-source.tsv",
                    )
                    assert MESH + "Deleted" in report
                    assert MESH + "T1" not in report
                    assert not ask(f'<{MESH}T1> <{VOCAB}prefLabel> "Original"@en')
                # The server holds the shared volume lock until shutdown.
                compose(
                    "run",
                    "--rm",
                    "--entrypoint",
                    "flock",
                    "mtw",
                    "--nonblock",
                    "/data/databases/mesh/.operation.lock",
                    "true",
                    success=False,
                )
                compose("down")
                compose("up", "-d", "--wait", "--wait-timeout", "60", "fuseki")
                assert ask(f'<{MESH}T1> <{VOCAB}prefLabel> "{label}"@en')
                compose("down")
                print(
                    f"PASS: {operation}, text search, locking, and persistence",
                    flush=True,
                )
        finally:
            compose("down", "--remove-orphans")
            for volume in volumes:
                subprocess.run(["docker", "volume", "rm", volume], check=True)


if __name__ == "__main__":
    main()
