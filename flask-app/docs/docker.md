# Docker installation and operations

Use Docker Desktop with Linux containers on Windows, or Docker Engine with Compose v2.
The complete installation needs no host Python, Java, or Jena.
It runs the MTW app, worker, and Fuseki separately with local HTTP access.
For production, use a trusted HTTPS proxy and secure cookies.
For Fuseki with the MTW app and worker on the host, see [Host development](docker-development.md).
For the old MTW 1.7.7 Docker setup, see the
[MTW 1.8.0 upgrade checklist and implementation status](docker-legacy-upgrade.md).

## Complete installation

### 1. Download and build

The default `MTW_VERSION` is `1.8.0`. To override it, select a published tag or full
commit. Use the same revision
for Compose and the source build. Download into an empty directory.
Set the selected revision before running these commands:

```powershell
$env:MTW_VERSION = "1.8.0"
Invoke-WebRequest "https://raw.githubusercontent.com/filak/MTW-MeSH/$env:MTW_VERSION/flask-app/compose.install.yaml" -OutFile compose.install.yaml
```

On Linux:

```bash
export MTW_VERSION=1.8.0
curl -fL "https://raw.githubusercontent.com/filak/MTW-MeSH/${MTW_VERSION}/flask-app/compose.install.yaml" -o compose.install.yaml
```

Run all commands from the Compose directory. The optional `.env` uses the shared
[`.env.example`](../.env.example). Keep an existing `.env`.
Use it for Docker paths, ports, volumes, runtime IDs, and build source only.
Save an overridden `MTW_VERSION` in `.env` for subsequent commands.
An absent or empty value uses `1.8.0`.
Both images build from the selected revision and use versioned image tags.
Use a full commit for an immutable source revision. Do not use a moving branch.
Remove an existing `MTW_SOURCE_CONTEXT` override to use the selected revision.
To test unpublished changes in a checkout, set `MTW_VERSION=local` and
`MTW_SOURCE_CONTEXT=.`. An explicit source context overrides the remote revision.
After changing the version, run the build command before starting containers.
On Linux, set `MTW_UID` and `MTW_GID` to the host owner's numeric IDs before preparation.

```text
docker compose -f compose.install.yaml build
docker compose -f compose.install.yaml run --rm app-prepare
```

### 2. Configure

Preparation copies missing defaults into host `instance/` and assigns ownership.
It preserves existing files. It does not initialize databases or create credentials.

Edit `instance/conf/mtw.ini`. Match the year, language, and namespaces to the RDF.
For local input, put the file in `instance/_data/imports/rdf/` and set:

```ini
[docker]
MESH_FILE = /input/rdf/mesh2027.nt.gz
```

Use the actual filename. To download instead, leave `MESH_FILE` empty and set
`MESH_URL`. Its default is `https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/mesh.nt.gz`.
Verify that the download matches `TARGET_YEAR`. Set `MESH_SHA256` for optional verification.
Keep private values in `instance/conf/cred/mtw.secrets.ini`.

Startup adapts `conf/mtw.ini` to Docker addresses, paths, SQLite, and local HTTP
cookies in a temporary copy. It preserves the host INI, CSRF, and worker authentication.
Restart the MTW app and worker after configuration edits.
Exports use `instance/_data/out/`; `EXP_DIR` is ignored. Move old exports manually if needed.

### 3. Start and log in

```text
docker compose -f compose.install.yaml up -d --wait --wait-timeout 1800
```

Compose validates configuration, prepares RDF in a new volume, and initializes new
SQLite or validates existing SQLite before starting the MTW app and worker.
Incomplete RDF, mismatched metadata, or a missing initialized SQLite file stops startup.
Restore matching data in these cases.

The first RDF load can exceed 30 minutes. After a timeout, check:

```text
docker compose -f compose.install.yaml logs rdf-init app-init
```

Open <http://127.0.0.1:5900/mtw/>. Select administrator login with username `admin`.
Read the password from `instance/conf/cred/docker-initial-admin-password.txt`.
Keep this file private.

Set `MTW_WEB_PREFIX=mesh` in `.env` for `/mesh/`, or `/` for the site root.
If you override the command with `web --prefix mesh`, also set `MTW_WEB_PREFIX=mesh`
for the health check.
Fuseki uses <http://127.0.0.1:3030/mesh/> without a GUI. The worker stays internal.
Only the local HTTP MTW app launcher uses `--relax`.

## Storage and preparation rules

Both Compose installations use these defaults:

| Storage | Container path | Contents |
| --- | --- | --- |
| Host `instance/` | `/app/instance` in the complete installation | Configuration, keys, resources, caches, sessions, exports, locks |
| Host `instance/_data/imports/` | `/input`, read-only | Database inputs in `db/`; RDF inputs in `rdf/` |
| Host `instance/_data/backups/` | `/backups` in tools | SQLite files in `db/`; RDF dumps in `rdf/`; full sets in `sets/` |
| Named `MTW_SQLITE_VOLUME` | `/app/instance/db` | Complete installation's live SQLite; overlays the host directory |
| Named `MTW_DATA_VOLUME` | `/data` in Fuseki | Live RDF and search index |

Import and backup defaults follow `MTW_INSTANCE_DIR`. Override them with
`MTW_INPUT_DIR` and `MTW_BACKUP_DIR`. Use forward slashes in Windows paths.
Existing `.env` overrides remain active; change old paths explicitly.
Host database files are not imported automatically.
Stop the host MTW app and worker before sharing their instance with the complete installation.
Stop development Fuseki if it shares a volume or port.

Each RDF preparation requires a fresh volume. A volume lock prevents concurrent
preparation and serving. After failed preparation, select another fresh volume.
Normal startup does not reload data. Never delete a volume during an operation.
Use `down` without `--volumes` for normal shutdown.

For `clean` or `update`, use `--url` instead of `--mesh` for an HTTPS download
without URL credentials. Add `--mesh-sha256 EXPECTED_SHA256` to verify the input.
Preparation records its checksum and year in `/data/ready.json`.

## Back up and restore the complete installation

### Back up

Stop writers and Fuseki. Use an unused backup name:

```text
docker compose -f compose.install.yaml stop web worker fuseki
docker compose -f compose.install.yaml run --rm rdf-tools backup --name before-update
docker compose -f compose.install.yaml up -d --wait
```

The set at `instance/_data/backups/sets/before-update/` contains checked SQLite,
all RDF graphs, translation RDF, configuration, resources, keys, the counter,
version metadata, and checksums. It excludes sessions, caches, locks, and exports.
Protect it because it contains private settings.

For separate files, stop the same processes and run:

```text
docker compose -f compose.install.yaml run --rm app-tools backup-sqlite --name before-update.bak
docker compose -f compose.install.yaml run --rm rdf-tools backup-rdf --name before-update.nq.gz
```

These write to host `backups/db/` and `backups/rdf/` without configuration or keys.
Prefer a full set for recovery. All backup commands refuse existing destinations.

### Restore

Restore accepts Jena RDF formats, including compressed N-Triples and N-Quads.
Use N-Quads to retain named graphs. Export raw TDB directories with compatible Jena tools first.
Restore rebuilds the index and checks SQLite integrity. It refuses existing destinations
and does not initialize or migrate SQLite. See [UTC migration](database.md#utc-database-migration).

For MSSQL or PostgreSQL, omit both management options. Restore with native backend tools
into a separate database, then select it in the main INI and private configuration.
Changing the backend does not transfer data.

Select unused `MTW_INSTANCE_DIR`, `MTW_SQLITE_VOLUME`, and `MTW_DATA_VOLUME`.
Keep previous storage for rollback. Set `MTW_BACKUP_DIR` to the existing backup parent.
Do not prepare the instance before restore.

```text
docker compose -f compose.install.yaml run --rm app-tools restore --bundle /backups/sets/before-update
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /backups/sets/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml run --rm app-prepare
docker compose -f compose.install.yaml up -d --wait
```

Restore verifies checksums and preserves identifiers and keys.
For native backups, use explicit files instead of `--bundle`:

```text
docker compose -f compose.install.yaml run --rm app-tools restore --database /input/db/mtw.bak --config /input/db/mtw.ini --admin /input/db/mtw-admin.tmp --counter /input/db/pid_counter.json
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /input/rdf/mesh-backup.nq.gz
```

Copy matching private settings into restored `conf/cred/`.
If historical UTC migration is required, keep writers stopped and validate before upgrading:

```text
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw.ini
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw.ini --upgrade
```

### Update annual RDF

Stop writers and take a full backup. Keep the stack stopped.
Select a fresh `MTW_DATA_VOLUME`. Keep the current SQLite volume and instance.
Put the new English dataset in `imports/rdf/`:

```text
docker compose -f compose.install.yaml run --rm rdf-tools update --year 2027 --mesh /input/rdf/mesh2027.nt.gz --translations /backups/sets/before-update/translation.nt.gz
docker compose -f compose.install.yaml run --rm app-tools update-year --year 2027
docker compose -f compose.install.yaml up -d --wait
```

Use `--backup /input/rdf/OLD-BACKUP.nt.gz` instead of `--translations` to extract
translations. See the translation limits under [Development updates](docker-development.md#development-updates).
Review namespace changes separately; use `--source-ns` for a versioned source namespace.

The update retains SQLite and translation identifiers, rebuilds the index, and reports
missing references without deleting them. `update-year` edits host `conf/mtw.ini`
and retains year history. Startup clears derived caches when RDF generation changes.
Read the report:

```text
docker compose -f compose.install.yaml exec fuseki cat /data/missing-source.tsv
```

For rollback, stop writers and restore matching instance, SQLite, and RDF snapshots
into unused storage. Keep old volumes until validation completes.

## Verify Docker changes

After building the images, run each check separately:

```text
python -m pytest tests/unit/docker -q
```

```text
python tests/docker_smoke.py
```

```text
python tests/docker_install_smoke.py
```

Smoke tests use synthetic data and disposable storage. They check preparation,
search, persistence, locking, and SQLite preservation; the complete installation
test also checks credentials, restart, backup, restore, and annual updates.
Its default prefix is `smoke/mesh`. Add `--prefix /` to check a root installation.
