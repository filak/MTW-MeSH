"""Exercise the complete Docker installation with disposable synthetic data."""

from contextlib import closing
import argparse
import configparser
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Verify initialization, restart, backup, restore, update, and login delivery."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prefix",
        default="smoke/mesh",
        help="Web URL prefix to exercise (use / for root)",
    )
    parser.add_argument(
        "--clean-only",
        action="store_true",
        help="Check startup, login, and backup only",
    )
    args = parser.parse_args()
    project = "mtw-install-test-" + uuid.uuid4().hex[:12]
    volumes = [
        project + "-rdf",
        project + "-db",
        project + "-restore-rdf",
        project + "-restore-db",
        project + "-update-rdf",
    ]
    with tempfile.TemporaryDirectory(prefix="mtw-install-test-") as temporary:
        root = Path(temporary).resolve()
        assert root.is_relative_to(Path(tempfile.gettempdir()).resolve())
        for directory in ("input", "instance", "backups", "restored-instance"):
            (root / directory).mkdir()
        (root / "input/rdf").mkdir()
        (root / "input/db").mkdir()
        original = '<http://id.nlm.nih.gov/mesh/T1> <http://id.nlm.nih.gov/mesh/vocab#prefLabel> "Original"@en .\n'
        (root / "input/rdf/mesh.nt").write_text(original, encoding="utf-8")
        (root / "input/rdf/new.nt").write_text(
            original.replace("Original", "Replacement"), encoding="utf-8"
        )
        env = dict(os.environ)
        env.update(
            MTW_VERSION=project,
            MTW_SOURCE_CONTEXT=str(ROOT),
            MTW_INSTANCE_DIR=(root / "instance").as_posix(),
            MTW_INPUT_DIR=(root / "input").as_posix(),
            MTW_BACKUP_DIR=(root / "backups").as_posix(),
            MTW_APP_PORT="0",
            MTW_APP_PREFIX=args.prefix,
            MTW_FUSEKI_PORT="0",
            MTW_DATA_VOLUME=volumes[0],
            MTW_SQLITE_VOLUME=volumes[1],
        )
        base = [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "-f",
            "compose.install.yaml",
            "-p",
            project,
        ]

        def compose(*args: str, success: bool = True) -> str:
            args = list(args)
            if "run" in args:
                for legacy, prefix in (
                    ("app-tools", ["instance"]),
                    ("rdf-tools", ["rdf"]),
                    ("app-prepare", []),
                ):
                    if legacy in args:
                        index = args.index(legacy)
                        if legacy != "app-prepare":
                            operation = (
                                args[index + 1] if len(args) > index + 1 else "--help"
                            )
                            args[index : index + 1] = [
                                "mtw",
                                *([] if operation == "backup" else prefix),
                            ]
                        break
            result = subprocess.run(
                [*base, *args],
                cwd=ROOT,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
            )
            if (result.returncode == 0) != success:
                logs = subprocess.run(
                    [*base, "logs", "--tail", "35"],
                    cwd=ROOT,
                    env=env,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    capture_output=True,
                )
                raise AssertionError(
                    result.stdout + result.stderr + logs.stdout + logs.stderr
                )
            return result.stdout

        def up() -> None:
            compose("up", "-d", "--wait", "--wait-timeout", "120")

        def ask(pattern: str) -> bool:
            return json.loads(
                compose(
                    "exec",
                    "-T",
                    "fuseki",
                    "curl",
                    "--fail",
                    "--silent",
                    "--data-urlencode",
                    "query=ASK { " + pattern + " }",
                    "-H",
                    "Accept: application/sparql-results+json",
                    "http://localhost:3030/mesh/query",
                )
            )["boolean"]

        try:
            compose("build", "app")
            compose("run", "--rm", "app-prepare")
            ini_path = root / "instance/conf/mtw.ini"
            ini = configparser.ConfigParser(interpolation=None)
            ini.read(ini_path, encoding="utf-8-sig")
            ini["appconf"]["TARGET_YEAR"] = "2026"
            ini["rdf"] = {"MESH_FILE": "/input/rdf/mesh.nt"}
            with ini_path.open("w", encoding="utf-8") as stream:
                ini.write(stream)
            source_ini = ini_path.read_bytes()
            up()
            assert ini_path.read_bytes() == source_ini
            compose(
                "exec",
                "-T",
                "app",
                "python",
                "-c",
                "import configparser, urllib.request, urllib.error; from itsdangerous import URLSafeTimedSerializer; c=configparser.ConfigParser(interpolation=None); c.read('/app/instance/conf/mtw-admin.tmp'); token=URLSafeTimedSerializer(c['worker']['API_KEY'], salt='mtw_api_worker').dumps('localhost'); assert urllib.request.urlopen('http://worker:5903/test?token='+token, timeout=5).status == 200\ntry:\n urllib.request.urlopen('http://worker:5903/test', timeout=5)\n raise AssertionError('Worker accepted missing token')\nexcept urllib.error.HTTPError as error:\n assert error.code == 403",
            )
            admin = (root / "instance/conf/mtw-admin.tmp").read_bytes()
            compose(
                "exec",
                "-T",
                "app",
                "python",
                "-c",
                "from pathlib import Path; import sys; import requests; s=requests.Session(); url='http://127.0.0.1:5900'+sys.argv[1]+'/login/'; assert s.get(url, timeout=5).status_code == 200; token=next(c.value for c in s.cookies if 'csrf' in c.name); response=s.post(url, data={'username':'admin','password':Path('/app/instance/conf/cred/docker-initial-admin-password.txt').read_text().strip(),'isadmin':'yes'}, headers={'X-CSRFToken':token,'Referer':url}, allow_redirects=False, timeout=5); assert response.status_code == 302, response.status_code",
                ("/" + args.prefix.strip().strip("/")).rstrip("/"),
            )
            initial_password = (
                root / "instance/conf/cred/docker-initial-admin-password.txt"
            )
            assert initial_password.is_file()
            assert not (
                root / "instance/db/mtw.db"
            ).exists()  # SQLite stays in its volume.
            # Store a translation through Fuseki so both loading and indexing are exercised.
            compose(
                "exec",
                "-T",
                "fuseki",
                "curl",
                "--fail",
                "--silent",
                "--data-urlencode",
                'update=INSERT DATA { <http://id.nlm.nih.gov/mesh/T1> <http://www.medvik.cz/schema/mesh/vocab/#prefLabel> "Preklad"@cs }',
                "http://localhost:3030/mesh/update",
            )
            up()  # Completed init services must be safe while the existing stack is running.
            assert (root / "instance/conf/mtw-admin.tmp").read_bytes() == admin
            compose("stop", "app", "worker", "fuseki")
            compose(
                "run", "--rm", "app-tools", "backup-sqlite", "--name", "snapshot.bak"
            )
            compose("run", "--rm", "mtw", "rdf", "backup", "--name", "snapshot.nq.gz")
            assert (root / "backups/db/snapshot.bak").is_file()
            assert (root / "backups/rdf/snapshot.nq.gz").is_file()
            compose(
                "run",
                "--rm",
                "app-tools",
                "backup-sqlite",
                "--name",
                "snapshot.bak",
                success=False,
            )
            compose(
                "run",
                "--rm",
                "mtw",
                "rdf",
                "backup",
                "--name",
                "snapshot.nq.gz",
                success=False,
            )
            compose("run", "--rm", "rdf-tools", "backup", "--name", "snapshot")
            bundle = root / "backups/sets/snapshot"
            with closing(sqlite3.connect(bundle / "management.db")) as connection:
                assert connection.execute("PRAGMA integrity_check").fetchall() == [
                    ("ok",)
                ]
                assert connection.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchone()
            assert (bundle / "manifest.json").is_file()
            compose("down")
            print(
                "PASS: complete installation, private credentials, idempotent startup, portable backup",
                flush=True,
            )
            if args.clean_only:
                return

            env.update(
                MTW_INSTANCE_DIR=(root / "restored-instance").as_posix(),
                MTW_DATA_VOLUME=volumes[2],
                MTW_SQLITE_VOLUME=volumes[3],
            )
            compose(
                "run",
                "--rm",
                "app-tools",
                "restore",
                "--bundle",
                "/backups/sets/snapshot",
            )
            compose(
                "run",
                "--rm",
                "rdf-tools",
                "restore",
                "--backup",
                "/backups/sets/snapshot/fuseki.nq.gz",
            )
            compose("run", "--rm", "app-prepare")
            up()
            assert (root / "restored-instance/conf/mtw-admin.tmp").read_bytes() == admin
            assert ask(
                '<http://id.nlm.nih.gov/mesh/T1> <http://www.medvik.cz/schema/mesh/vocab/#prefLabel> "Preklad"@cs'
            )
            compose("down")
            print(
                "PASS: matching SQLite, configuration, keys, and RDF restore",
                flush=True,
            )

            env["MTW_DATA_VOLUME"] = volumes[4]
            compose(
                "run",
                "--rm",
                "rdf-tools",
                "update",
                "--target-year",
                "2027",
                "--mesh",
                "/input/rdf/new.nt",
                "--translations",
                "/backups/sets/snapshot/translation.nt.gz",
            )
            compose("run", "--rm", "app-tools", "update-year", "--target-year", "2027")
            up()
            assert ask(
                '<http://id.nlm.nih.gov/mesh/T1> <http://id.nlm.nih.gov/mesh/vocab#prefLabel> "Replacement"@en'
            )
            assert ask(
                '<http://id.nlm.nih.gov/mesh/T1> <http://www.medvik.cz/schema/mesh/vocab/#prefLabel> "Preklad"@cs'
            )
            assert (root / "restored-instance/conf/mtw-admin.tmp").read_bytes() == admin
            compose("down")
            print(
                "PASS: annual update with preserved translations, SQLite, and administrator keys",
                flush=True,
            )
        finally:
            compose("down", "--remove-orphans")
            image = "mtw-mesh:" + project
            result = subprocess.run(
                ["docker", "image", "inspect", image], capture_output=True
            )
            if result.returncode == 0:
                subprocess.run(["docker", "image", "rm", image], check=True)
            for volume in volumes:
                result = subprocess.run(
                    ["docker", "volume", "inspect", volume], capture_output=True
                )
                if result.returncode == 0:
                    subprocess.run(["docker", "volume", "rm", volume], check=True)


if __name__ == "__main__":
    main()
