# Docker installation and operations

See [README.md](../README.md) for host setup, testing, and production deployment.

## Complete Docker installation

This evaluation setup runs web, worker, and Fuseki in separate Linux containers
with SQLite. Use Docker Desktop with Linux containers on Windows, or Docker Engine
with Compose v2 on Linux. No host Git, Python, Java, or Jena installation is required.
Web uses HTTP on loopback. For production, use a trusted HTTPS proxy and secure cookies.

### Get the installation files

In an empty directory, download `compose.install.yaml` and `docker/install.env.example`
from the same published revision. Save the example as `.env`.
After publication on `main`, use PowerShell:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -OutFile compose.install.yaml
Invoke-WebRequest https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/docker/install.env.example -OutFile .env
```

On Linux, use:

```bash
curl -fL https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -o compose.install.yaml
curl -fL https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/docker/install.env.example -o .env
```

For repeatable builds, set `MTW_SOURCE_CONTEXT` to the Git URL with a published tag
or full commit hash, followed by `:flask-app`. Compose builds `mtw-mesh:app` and
`mtw-mesh:fuseki` from this source. Preserve `.env` during upgrades.
To test unpublished changes from a local checkout, copy `docker/install.env.example`
to `.env.install`, set `MTW_SOURCE_CONTEXT=.`, and run from `flask-app/`.
Add `--env-file .env.install` after `docker compose` in each command below.
This keeps the installation settings separate from an existing development `.env`.
Remote builds require the selected revision to contain these Docker files.

### Configure storage and MeSH

In `.env`, set the release year, target language, target namespace, and `MTW_SOURCE_NS`
to match the RDF. Set `MTW_MESH_URL` to the official English RDF URL, or put a local
`.nt` or `.nt.gz` file in the input folder and set `MTW_MESH_FILE=/input/FILENAME`.
The local file takes precedence. Use `MTW_MESH_SHA256` for checksum verification.
Review namespace changes before applying them to existing translations.
After initialization, edit the host `mtw-data/instance/conf/mtw-docker.ini`;
environment defaults do not replace existing settings.

| Host or Docker storage | Container path | Contents |
| --- | --- | --- |
| Host `mtw-data/instance/` | `/app/instance` | Configuration, private keys, resources, caches, sessions, shared locks, and exports |
| Named volume `MTW_SQLITE_VOLUME` | `/app/instance/db` | Live SQLite; overlays the host `instance/db` directory |
| Host `mtw-data/input/` | `/input`, read-only | Local RDF inputs |
| Host `mtw-data/backups/` | `/backups` in tools | Portable backup sets and restore inputs |
| Named volume `MTW_DATA_VOLUME` | `/data` in Fuseki | Live RDF and Lucene index |

Override host paths with `MTW_INSTANCE_DIR`, `MTW_INPUT_DIR`, and `MTW_BACKUP_DIR`.
Use forward slashes on Windows, for example `D:/MTW/backups`.
Use a dedicated instance directory. On Linux, set `MTW_UID` and `MTW_GID` to its owner's
numeric IDs. Setup assigns file ownership, and all services run with these IDs.
Web and worker share exports and locks; only web opens SQLite during normal operation.

### Clean installation and startup

```
docker compose -f compose.install.yaml up --build -d --wait --wait-timeout 1800
```

First startup validates and loads English RDF, builds the index, initializes UTC SQLite,
and creates missing resources, administrator credentials, and worker keys.
Later startups preserve data, configuration, and keys. Incomplete volumes are rejected.
The first load can take more than 30 minutes. If the wait command times out, check
`docker compose -f compose.install.yaml logs rdf-init app-init` before taking action.
Do not delete a volume while its loading operation is running.

Read the private initial password from
`mtw-data/instance/conf/cred/docker-initial-admin-password.txt`.
Open <http://127.0.0.1:5900/mtw/> (or `MTW_WEB_PORT`) and select administrator login.
The login is `admin`, unless changed with `MTW_ADMIN_LOGIN`.
The worker is internal with token authentication enabled.
Only the local HTTP web launcher uses `--relax`.
Fuseki is at <http://127.0.0.1:3030/mesh/> without an administration GUI.
Startup does not reload RDF or migrate databases. A missing SQLite file in an existing
instance causes startup to stop.

### Back up the complete installation

Stop writers and Fuseki. Then run the backup job with an unused name:

```
docker compose -f compose.install.yaml stop web worker fuseki
docker compose -f compose.install.yaml run --rm rdf-tools backup --name before-update
docker compose -f compose.install.yaml up -d --wait
```

`mtw-data/backups/before-update/` contains integrity-checked `management.db`,
`fuseki.nq.gz` (all graphs), `translation.nt.gz` (default-graph MTW predicates),
configuration, resources, administrator keys, `conf/pid_counter.json`, RDF metadata,
and checksums. Sessions, caches, locks, and generated exports are excluded.
The job locks the RDF volume, refuses existing names, and publishes only after success.
Protect backups because they contain private settings and keys.

### Restore a matching backup set

Use a new host instance directory, a new `MTW_SQLITE_VOLUME`, and a new
`MTW_DATA_VOLUME`. Keep previous storage for rollback.
Place the backup directory under the configured host backup folder.
Restore the management files and RDF before starting the stack:

```
docker compose -f compose.install.yaml run --rm app-tools restore --bundle /backups/before-update
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /backups/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml up -d --wait
```

Restore verifies checksums, refuses an existing installation, and preserves data,
keys, namespaces, and the counter. It adapts the INI to Docker addresses and SQLite.
For a native installation, supply individual files instead:

```
docker compose -f compose.install.yaml run --rm app-tools restore --database /backups/legacy/mtw.db --config /backups/legacy/mtw.ini --admin /backups/legacy/mtw-admin.tmp --counter /backups/legacy/pid_counter.json
docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /backups/legacy/mesh.nt.gz
```

Copy matching private INI settings into the restored host `instance/conf/cred/`
before startup. Preserve the historical `TIMEZONE` value.
If the database requires UTC conversion, run the migration explicitly before startup.
Do not initialize or stamp the restored database:

```
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw-docker.ini
docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/migrate-database.py --config conf/mtw-docker.ini --upgrade
```

### Update the official annual MeSH RDF

Stop writers, create a matching backup, and leave the stack stopped.
Change `MTW_DATA_VOLUME` to a new name. Keep the current SQLite volume and instance.
Put the new English dataset in the input directory, then run:

```
docker compose -f compose.install.yaml run --rm rdf-tools update --year 2027 --mesh /input/mesh2027.nt.gz --translations /backups/before-update/translation.nt.gz
docker compose -f compose.install.yaml run --rm app-tools update-year --year 2027
docker compose -f compose.install.yaml up -d --wait
```

Use `--url` instead of `--mesh` to download the dataset.
Use `--backup /input/OLD-BACKUP.nt.gz` instead of `--translations` to extract with
`mesh-nt2trx.py`. Use a reviewed Jena export for additional predicates or named graphs.
Pass `--source-ns` if the new English data uses a versioned source namespace.
Review namespace changes before loading them into an existing translation.
The update retains SQLite and translation identifiers, rebuilds the text index,
and writes `/data/missing-source.tsv`. It does not delete missing references.
The explicit year command retains previous years and updates the annual dates.
Startup clears derived application caches when the RDF generation changes.
Review the report with:

```
docker compose -f compose.install.yaml exec fuseki cat /data/missing-source.tsv
```

Stop the installation with `docker compose -f compose.install.yaml down`.
Do not add `--volumes` during normal shutdown. For rollback, stop writers, select
the previous RDF volume, and restore the matching instance and SQLite backup into
fresh storage. Restore matching snapshots if writes occurred after switching.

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
`MTW_INPUT_DIR` selects the read-only import directory. Its default is `docker/input/`.
Use forward slashes for Windows paths in `.env`, for example `D:/MTW/import`.
`MTW_MANAGEMENT_DIR` selects the SQLite destination directory. Its default is `instance/db/`.
`MTW_JAVA_OPTIONS` sets the Java heap limits. Allow additional Docker memory for
Python, native memory, loading, and indexing.

Each preparation operation requires an empty destination volume.
An exclusive volume lock prevents serving and preparation at the same time.
Failed preparation leaves the volume incomplete. Select another fresh volume
before retrying. Do not remove a volume that contains data you need.
Normal startup does not download, reload, or replace data.

For `clean` or `update`, you can replace `--mesh /input/mesh2026.nt.gz` with
`--url https://YOUR-OFFICIAL-SOURCE/mesh2026.nt.gz`.
Use the exact official download URL. URLs must use HTTPS and contain no credentials.
Add `--mesh-sha256 EXPECTED_SHA256` to verify the compressed input before loading.
The operation records the input SHA256 and release year in `/data/ready.json`.

### Restore an existing installation

Stop all writers. Take matching RDF and management database backups.
Retain configuration, namespaces, private administrator file, and the custom concept
counter from the configured temporary directory. Evaluate with copies.

Put the RDF dump and SQLite backup in `MTW_INPUT_DIR`.
Restore into a fresh `MTW_DATA_VOLUME` and an unused SQLite filename:

```
docker compose run --rm tools restore --backup /input/mesh-backup.nq.gz --management-db /input/mtw-backup.db --management-name mtw-evaluation.db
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
docker compose run --rm tools update --year 2027 --mesh /input/mesh2027.nt.gz --backup /input/mesh-backup.nt.gz
```

`src/tools/mesh-nt2trx.py` extracts predicates in
`http://www.medvik.cz/schema/mesh/vocab/#` from N-Triples and stops if no translation triples exist.
For N-Quads or additional predicates, supply a reviewed, complete Jena translation export
with `--translations /input/translation.nt.gz` instead of `--backup`.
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

The host backup directory defaults to `docker/backups/`. The tool reads the host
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

This test runs web and worker with synthetic data. It checks installation, restart,
credentials, backup, restore, and annual updates, then removes test storage.
