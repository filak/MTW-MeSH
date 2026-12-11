# Docker installation and operations

See [README.md](../README.md) for host development setup.

## Complete Docker installation

This local evaluation setup runs web, worker, and Fuseki in separate Linux containers.
Use Docker Desktop with Linux containers on Windows, or Docker Engine with Compose v2.
The host needs no Python, Java, or Jena installation.
For production, use a trusted HTTPS proxy and secure cookies.

### 1. Download Compose

Download `compose.install.yaml` into an empty installation directory.
Use the same published revision for Compose and the source build.
After publication on `main`, use PowerShell:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -OutFile compose.install.yaml
```

On Linux:

```bash
curl -fL https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -o compose.install.yaml
```

An `.env` file is optional. Keep an existing development `.env`.
Use the root [`.env.example`](../.env.example) as the template for either installation.
Use `.env` only for Docker ports, volume names, paths, build source, and runtime IDs.
For repeatable builds, set `MTW_SOURCE_CONTEXT` to a published Git revision.
To test unpublished changes in a checkout, set `MTW_SOURCE_CONTEXT=.`.
The commands below run from the directory that contains Compose.

### 2. Prepare the host instance

```text
docker compose -f compose.install.yaml build
docker compose -f compose.install.yaml run --rm app-prepare
```

Preparation copies missing repository defaults from the application image.
It preserves existing files, including comments in the INI.
It does not initialize either database or create administrator credentials.
The host layout is:

```text
instance/
  conf/mtw.ini
  _data/
    imports/
      db/
      rdf/
    backups/
      db/
      rdf/
      sets/
```

Review `instance/conf/mtw.ini`. Set its year, language, and namespaces to match the RDF.
For local RDF, put the input in `instance/_data/imports/rdf/` and add:

```ini
[docker]
MESH_FILE = /input/rdf/mesh2027.nt.gz
```

Use the actual filename. A local file takes precedence over a download URL.
To download instead, leave `MESH_FILE` empty and set `[docker] MESH_URL`.
The default URL is `https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/mesh.nt.gz`.
Check that the official download contains the release selected by `TARGET_YEAR`.
Use `[docker] MESH_SHA256` for optional input checksum verification.
Keep private values in `instance/conf/cred/mtw.secrets.ini`.

Docker always reads the host `conf/mtw.ini`.
It applies Docker service addresses, container paths, SQLite selection, and local
HTTP cookie settings to a temporary copy. It keeps CSRF and worker authentication enabled.
Startup does not rewrite the host INI. Restart web and worker after configuration edits.
Exports and downloads always use host `instance/_data/out/`.
The legacy `EXP_DIR` setting is ignored. Existing files in custom export directories
are not moved automatically.
On Linux, set `MTW_UID` and `MTW_GID` to the host owner's numeric IDs before preparation.
Preparation assigns ownership of instance files to these IDs.

### 3. Install and start

```text
docker compose -f compose.install.yaml up -d --wait --wait-timeout 1800
```

Compose validates configuration before RDF preparation.
It loads RDF and builds the index only in a new volume.
It then initializes new UTC SQLite, or validates an existing database without migration.
Web and worker start only after their dependencies are ready.
An incomplete RDF volume, mismatched RDF metadata, or a missing initialized SQLite
file stops installation. Restore matching data instead of creating an empty replacement.

The first RDF load can take more than 30 minutes.
If the command times out, inspect `docker compose -f compose.install.yaml logs rdf-init app-init`.
Do not delete a volume while an operation is running.
Open <http://127.0.0.1:5900/mtw/> and select administrator login.
To change the web URL prefix, set `MTW_WEB_PREFIX` in `.env` before startup.
For example, `MTW_WEB_PREFIX=mesh` serves `/mesh/`. Use `/` for the site root.
The web launcher and health check use the same setting.
When you override the container command with `web --prefix mesh`, also set
`MTW_WEB_PREFIX=mesh` so the health check uses the same prefix.
The default login is `admin`. Read the generated password from
`instance/conf/cred/docker-initial-admin-password.txt`. Keep this file private.
Fuseki uses <http://127.0.0.1:3030/mesh/> without an administration GUI.
The worker is internal. Only the local HTTP web launcher uses `--relax`.

### Storage and shared development files

| Host or Docker storage | Container path | Contents |
| --- | --- | --- |
| Host `instance/` | `/app/instance` | INI, keys, resources, caches, sessions, exports, and locks |
| Host `instance/_data/imports/` | `/input`, read-only | SQLite inputs in `db/`; RDF inputs in `rdf/` |
| Host `instance/_data/backups/` | `/backups` in tools | SQLite `.bak` files, RDF dumps, and complete sets |
| Named `MTW_SQLITE_VOLUME` | `/app/instance/db` | Live SQLite; overlays the host database directory |
| Named `MTW_DATA_VOLUME` | `/data` in Fuseki | Live RDF and search index |

Both Compose installations use these import and backup defaults.
They follow `MTW_INSTANCE_DIR` when it is changed.
Optional `MTW_INPUT_DIR` and `MTW_BACKUP_DIR` override the parent directories.
Use forward slashes for Windows paths.
Existing `.env` path overrides retain their values. Change old `docker/input`,
`docker/backups`, or `mtw-data` paths explicitly to adopt this layout.
Live Docker databases remain in named volumes. Host database files are not imported automatically.
Stop host web and worker before using the same instance with the complete installation.
Stop development Fuseki too if it shares the volume or published port.

### Back up to the host

For a matching full backup, stop writers and Fuseki, then use an unused set name:

```text
docker compose -f compose.install.yaml stop web worker fuseki
docker compose -f compose.install.yaml run --rm rdf-tools backup --name before-update
docker compose -f compose.install.yaml up -d --wait
```

The result is `instance/_data/backups/sets/before-update/`.
It contains integrity-checked SQLite, all RDF graphs, extracted translation RDF,
configuration, resources, keys, the counter, version metadata, and checksums.
It excludes sessions, caches, stale locks, and generated exports.
Protect backup sets because they contain private settings.

For separate backup files, stop the same processes and run:

```text
docker compose -f compose.install.yaml run --rm app-tools backup-sqlite --name before-update.bak
docker compose -f compose.install.yaml run --rm rdf-tools backup-rdf --name before-update.nq.gz
```

These write directly to host `backups/db/` and `backups/rdf/`.
All backup commands refuse existing destinations. There is no manual container copy step.
Docker UTC migration `.bak` files also go directly to `backups/db/`.
Separate files do not include configuration and keys. Prefer a full set for installation recovery.

### Restore a matching set

Select a new `MTW_INSTANCE_DIR`, `MTW_SQLITE_VOLUME`, and `MTW_DATA_VOLUME`.
Keep the previous storage for rollback. Set `MTW_BACKUP_DIR` to the existing host
backup parent so the new installation can read the set.
Do not run preparation before restore; restore requires an unused instance.

```text
docker compose -f compose.install.yaml run --rm app-tools restore --bundle /backups/sets/before-update
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /backups/sets/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml run --rm app-prepare
docker compose -f compose.install.yaml up -d --wait
```

Restore verifies checksums before restoring data. It preserves identifiers and keys.
For native backups, use explicit files instead of `--bundle`:

```text
docker compose -f compose.install.yaml run --rm app-tools restore --database /input/db/mtw.bak --config /input/db/mtw.ini --admin /input/db/mtw-admin.tmp --counter /input/db/pid_counter.json
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /input/rdf/mesh-backup.nq.gz
```

Copy matching private settings into the restored `conf/cred/` directory.
Historical UTC migration remains explicit. Stop all writers first.
The restored INI is adapted to Docker SQLite settings:

```text
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw.ini
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw.ini --upgrade
```

### Update the official annual RDF

Stop writers and take a matching full backup. Keep the stack stopped.
Select a fresh `MTW_DATA_VOLUME`. Retain the current SQLite volume and instance.
Put the new English dataset in `imports/rdf/`, then run:

```text
docker compose -f compose.install.yaml run --rm rdf-tools update --year 2027 --mesh /input/rdf/mesh2027.nt.gz --translations /backups/sets/before-update/translation.nt.gz
docker compose -f compose.install.yaml run --rm app-tools update-year --year 2027
docker compose -f compose.install.yaml up -d --wait
```

Use `--url` instead of `--mesh` for an HTTPS download.
Use `--backup /input/rdf/OLD-BACKUP.nt.gz` instead of `--translations` to extract translations.
Use a reviewed translation export for additional predicates or named graphs.
Pass `--source-ns` for a versioned source namespace. Review namespace changes separately.
The update retains SQLite and translation identifiers, rebuilds the index, and writes
`/data/missing-source.tsv`. It does not delete missing references.
The explicit `update-year` command edits host `conf/mtw.ini` and retains year history.
Startup clears derived caches when RDF generation changes.
Read the report with `docker compose -f compose.install.yaml exec fuseki cat /data/missing-source.tsv`.

Stop normally with `docker compose -f compose.install.yaml down`, without `--volumes`.
For rollback, stop writers and restore matching instance, SQLite, and RDF snapshots
into unused storage. Keep old volumes until validation completes.

## Docker Fuseki for development

This mode runs only Fuseki in Docker. Run web and worker on the host with SQLite,
MSSQL, or PostgreSQL. Follow [Development](../README.md#development) for prerequisites and a new dataset.
Run Docker commands from `flask-app/`.
The `mtw-mesh` image includes Python 3.12, Java 21, Jena 5.6.0, and Fuseki 5.6.0.
Builds check the Jena archives against published SHA512 checksums.

### Docker configuration and image build

Create `.env` from `.env.example` only if absent, then run `docker compose build`.
Keep the same `.env` for preparation and serving.
`MTW_DATA_VOLUME` selects the named volume for RDF and its Lucene index.
`MTW_INPUT_DIR` selects the read-only import directory. Its default is `instance/_data/imports/`. Use its `rdf/` and `db/` subdirectories.
Use forward slashes for Windows paths in `.env`, for example `D:/MTW/import`.
`MTW_MANAGEMENT_DIR` selects the SQLite destination directory. Its default is `instance/db/`.
`MTW_JAVA_OPTIONS` sets the Java heap limits. Allow additional Docker memory for
Python, native memory, loading, and indexing.

Each preparation operation requires an empty destination volume.
An exclusive volume lock prevents serving and preparation at the same time.
Failed preparation leaves the volume incomplete. Select another fresh volume
before retrying. Do not remove a volume that contains data you need.
Normal startup does not download, reload, or replace data.

For `clean` or `update`, you can replace `--mesh /input/rdf/mesh2026.nt.gz` with
`--url https://YOUR-OFFICIAL-SOURCE/mesh2026.nt.gz`.
Use the exact official download URL. URLs must use HTTPS and contain no credentials.
Add `--mesh-sha256 EXPECTED_SHA256` to verify the compressed input before loading.
The operation records the input SHA256 and release year in `/data/ready.json`.

### Restore an existing installation

Stop all writers. Take matching RDF and management database backups.
Retain configuration, namespaces, private administrator file, and the custom concept
counter from the configured temporary directory. Evaluate with copies.

Put RDF inputs in `instance/_data/imports/rdf/`. Put SQLite inputs in `instance/_data/imports/db/`.
Restore into a fresh `MTW_DATA_VOLUME` and an unused SQLite filename:

```
docker compose run --rm tools restore --backup /input/rdf/mesh-backup.nq.gz --management-db /input/db/mtw-backup.bak --management-name mtw-evaluation.db
```

Restore accepts Jena RDF formats, including `.nt`, `.nt.gz`, `.nq`, and `.nq.gz`.
Use N-Quads to retain named graphs. Export raw TDB directories with compatible Jena tools first.
Restore rebuilds the index and uses the SQLite backup API with integrity checks.
It refuses an existing destination and does not initialize or migrate the database.
Set `SQLITE_DB = mtw-evaluation` in the selected main INI.
Follow the [UTC migration procedure](database.md#utc-database-migration) if conversion is required.

For MSSQL or PostgreSQL, omit `--management-db` and `--management-name`.
Restore the management backup with the backend's native tools into a separate database.
Select that database in the main INI and private configuration.
Do not change the backend to transfer data.

### Update the official annual MeSH RDF

Stop all writers. Take consistent RDF and management database backups.
Keep the current volume name for rollback. Set `MTW_DATA_VOLUME` in `.env` to a
new name, for example `mtw-mesh-2027`. Keep the old volume.
Put the new English dataset and current N-Triples backup in `MTW_INPUT_DIR`:

```
docker compose run --rm tools update --year 2027 --mesh /input/rdf/mesh2027.nt.gz --backup /input/rdf/mesh-backup.nt.gz
```

`src/tools/mesh-nt2trx.py` extracts predicates in
`http://www.medvik.cz/schema/mesh/vocab/#` from N-Triples and stops if no translation triples exist.
For N-Quads or additional predicates, supply a reviewed, complete Jena translation export
with `--translations /input/rdf/translation.nt.gz` instead of `--backup`.
Standalone splitter output is also supported.

Use `--url` instead of `--mesh` to download the new English dataset.
The operation loads the new English data and extracted translations into the fresh
volume. It builds the text index. It does not modify the management database.
It writes `/data/missing-source.tsv` with translation references to English resources
that have no remaining source statements in the default graph. It does not delete them.
For a versioned source namespace, pass `--source-ns` with the corresponding URI.
Review translation preservation and this report before resuming writers.

### Start, validate, and switch

```
docker compose up -d --wait fuseki
docker compose logs fuseki
```

Fuseki listens at `http://127.0.0.1:3030/mesh/` by default.
The development GUI at <http://127.0.0.1:3030/> allows anonymous administration on
host loopback only. Keep preparation in the `clean`, `restore`, and `update` tools;
do not create or delete managed datasets in the GUI. The complete installation has no GUI.
To enable the GUI for a prepared dataset, keep `.env` and `MTW_DATA_VOLUME`, then run:

```powershell
docker compose build
docker compose up -d --wait --force-recreate fuseki
```

Do not run `clean` again for this change.
Set the host application's main INI values:

```ini
[appconf]
USE_PROP_LISTS = True

[sparqlconf]
SPARQL_HOST = http://127.0.0.1:3030/
SPARQL_DATASET = mesh
```

Set `SOURCE_NS` to match the resource URIs in the supplied RDF.
Preserve the previous `TARGET_NS` and `TARGET_LANG` when restoring or updating.
Do not rewrite namespaces during an annual update without a separate migration.

After a restore or update, start the web application and worker.
Check descriptor browsing, English and translated search, users, audit records,
statistics, and exports before enabling writes.
Only `update` creates the missing-source report. To read it, use:

```
docker compose exec fuseki cat /data/missing-source.tsv
```

To stop the selected stack, use `docker compose down` without `--volumes`.
To roll back, stop writers and the stack. Restore the previous `MTW_DATA_VOLUME`
in `.env`, then start Fuseki again. If writes occurred after switching, restore the
matching management backup and RDF backup together to retain audit consistency.
Do not use `docker compose down --volumes` for normal shutdown or rollback.

### Back up a host development installation

Stop the host web application and worker. Stop Fuseki, then use the same backup tool:

```
docker compose stop fuseki
docker compose run --rm tools backup --name development-snapshot
docker compose up -d --wait fuseki
```

The host backup directory defaults to `instance/_data/backups/sets/`. The tool reads the host
instance and SQLite directory configured in `.env`. For another SQLite filename,
add `--management-name FILENAME.db`. The default is `mtw.db`.
Restart the host web application and worker after the backup completes.

### Verify the Docker setup

After building the image, run each check separately:

```
python -m pytest tests/unit/docker -q
```

```
python tests/docker_smoke.py
```

The smoke test checks preparation, search, named graphs, SQLite preservation,
locking, and persistence with synthetic data in disposable containers and volumes.

To verify the complete installation after building both images, run:

```
python tests/docker_install_smoke.py
```

The complete installation smoke test uses `smoke/mesh` as its default web prefix.
Use `python tests/docker_install_smoke.py --prefix /` to check a root installation.

This test runs web and worker with synthetic data. It checks installation, restart,
credentials, backup, restore, and annual updates, then removes test storage.
