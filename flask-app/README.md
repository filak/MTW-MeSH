# MTW-MeSH web application

MTW-MeSH supports translation of English MeSH into configured target languages.
See [specs/PROJECT.md](specs/PROJECT.md) for development and operations constraints.

> This project uses LLM assisted programming tools.

## Development

Use Python 3.12, Git, and Docker Compose v2.
On Windows, use Docker Desktop with Linux containers. On Linux, use Docker Engine.
Start Docker before running the commands below.
This procedure creates a new English-only RDF dataset in Docker.
Run the web application and worker on the host for development.
For a complete container installation, use [Complete Docker installation](#complete-docker-installation).
SQLite is the default database. MSSQL and PostgreSQL are supported.
For existing data, use the [Docker restore or update procedures](#docker-fuseki-for-development).
Do not initialize a management database restored from backup.

Run the following commands.

1. Clone the repository and create the virtual environment:

   ```powershell
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH\flask-app
   py -3.12 -m venv venv
   .\venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   ```

   ```bash
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH/flask-app
   python3.12 -m venv venv
   source venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   ```

   For runtime dependencies only, use `requirements_mtw.txt`.

2. If `.env` does not exist, copy `.env.example` to `.env`.
   Keep an existing `.env` and its settings.

   ```powershell
   Copy-Item .env.example .env
   ```

   On Linux, use `cp .env.example .env`.
   Set `MTW_DATA_VOLUME` to an unused volume name, such as `mtw-mesh-dev-2026`.
   Keep any existing volume that contains data you need.
   Deleting a Docker image does not delete its data volume.

3. Download the official English MeSH RDF as N-Triples, optionally gzip compressed.
   Put `mesh2026.nt.gz` in `docker/input/`, or in the directory selected by
   `MTW_INPUT_DIR` in `.env`.
   Run each command below from `flask-app/`:

   ```powershell
   docker compose build
   docker compose run --rm tools clean --year 2026 --mesh /input/mesh2026.nt.gz
   docker compose up -d --wait fuseki
   ```

   Use the release year and filename that match your input.
   The `clean` operation requires an empty volume.
   It loads the English dataset and builds the multilingual search index.
   It does not create translation triples.
   Normal startup does not reload the dataset.

4. Validate the dataset with a small SPARQL query. In PowerShell, run:

   ```powershell
   Invoke-RestMethod -Uri 'http://127.0.0.1:3030/mesh/query' -Method Post -Body @{ query = 'ASK { ?s ?p ?o }' } -Headers @{ Accept = 'application/sparql-results+json' } -TimeoutSec 30
   ```

   On Linux, run:

   ```bash
   curl --fail --max-time 30 -H 'Accept: application/sparql-results+json' --data-urlencode 'query=ASK { ?s ?p ?o }' http://127.0.0.1:3030/mesh/query
   ```

   The response must contain `boolean` with the value `True` (JSON: `true`).
   Open <http://127.0.0.1:3030/> for the Fuseki GUI.
   Select the `mesh` dataset to run queries and inspect data.
   The dataset endpoint remains `http://127.0.0.1:3030/mesh/`.

5. For a new installation, initialize the configured database:

   ```
   python src/init-database.py --config conf/mtw.ini
   ```

6. Create the administrator configuration. Replace both placeholder values:

   ```
   python src/set-mtw-admin.py --login 'admin' --pwd 'test'
   ```

   This command writes `instance/conf/mtw-admin.tmp`, including authentication keys.
   Keep this file private. Run the command again only to reset credentials and keys.

7. Start the worker and web application in separate terminals.
   Activate the virtual environment in each terminal. Run from `flask-app/`:

   ```
   python src/run-worker-dev.py
   ```

   ```
   python src/run-server-dev.py
   ```

   Open <http://127.0.0.1:5900/mtw/>

   Log in and check descriptor browsing and English search.
   Check translated search after loading translation RDF.
   A clean installation has no previous users or audit records to validate.

To stop Fuseki, use `docker compose down` without `--volumes`.
For Docker storage settings, restore, update, and backup procedures, see
[Docker Fuseki for development](#docker-fuseki-for-development).

## Database configuration

SQLite is the default backend. The default file is `instance/db/mtw.db`.
Set `[appconf] SQLITE_DB` to select another filename.

Before a production upgrade, stop writers and take a consistent database backup.
Validate the upgrade on a restored copy before deployment.

Normal startup validates the schema without creating or altering tables.
Changing `DATABASE_TYPE` selects another database. It does not transfer data.
Initialize each new database once with `src/init-database.py`.

### UTC database migration

The upgrade to MTW-MeSH version **1.8+** requires an explicit Alembic migration of existing databases.

The web application refuses databases without the UTC revision.
New databases created with `init-database.py` already use UTC.
Do not use `alembic stamp` to bypass conversion of an existing database.

Set the historical source timezone in the selected main INI file:

```ini
[appconf]
TIMEZONE = Europe/Prague
```

If `TIMEZONE` is absent or empty, the migration uses the local machine timezone.

1. Stop all database writers, including the web application and administration tools.
2. Take a consistent backup for the rehearsal. Verify that the backup can be restored.
   For SQLite, `--upgrade` also creates and integrity-checks an automatic backup
   beside the database before applying changes. The filename is
   `<database filename>.pre-utc-<UTC timestamp>-<unique suffix>.bak`.
   The command logs the backup path. If backup creation or validation fails,
   the migration stops without applying changes. Retain the backup for rollback.
   Validation-only runs and databases already at the UTC revision create no backup.
   Other database backends require a manually verified backup.
3. Test the migration on a restored copy first.
4. Validate the selected database without changing it:

   ```
   python src/migrate-database.py --config conf/mtw.ini
   ```

5. Apply the migration explicitly:

   ```
   python src/migrate-database.py --config conf/mtw.ini --upgrade --vacuum
   ```

6. Restart the application after the migration and any requested compaction succeed.

The Windows build provides `migrate-database.exe` with the same arguments.
If rollback is required, restore the backup and the matching application version.
The migration does not provide an automatic downgrade.

### MSSQL configuration

Create an empty SQL Server database. Install the configured Microsoft ODBC driver.
Select MSSQL in the main INI file:

```ini
[appconf]
DATABASE_TYPE = mssql
MSSQL_DB = mtw_server
```

`MSSQL_DB` is independent of `SQLITE_DB`.
Select a database collation with the required case and accent comparison rules.
Configure the server certificate to support the selected encryption settings.

Copy `instance/conf/cred/mtw.secrets.example.ini` to
`instance/conf/cred/mtw.secrets.ini`. Set the connection values and replace the credentials:

```ini
[mssql]
MSSQL_HOST = 127.0.0.1
MSSQL_PORT = 1433
MSSQL_DRIVER = ODBC Driver 18 for SQL Server
MSSQL_ENCRYPT = yes
MSSQL_LONGASMAX = yes
MSSQL_USR = replace-with-database-user
MSSQL_PWD = replace-with-database-password
```

Keep `MSSQL_DB` in each main INI file (default `mtw`).
Keep all other `MSSQL_*` values in the private `[mssql]` section, shared by all configurations.
For existing installations, move misplaced values to these sections.
The loader ignores private `MSSQL_DB` values and main-INI connection settings.
The web process loads MSSQL credentials only when MSSQL is selected.

If startup cannot validate the database, follow the checks in the console message.
Recognized SQL Server failures identify authentication, database access, certificate,
connection timeout, or permission checks. The message includes a recognized SQLSTATE
when available. Other failures show a configuration and schema permission checklist.
Raw driver messages are omitted because they can contain credentials.
Do not initialize an existing database to repair a connection failure.
Changing `DATABASE_TYPE` selects another database. It does not transfer existing data.

### PostgreSQL configuration

The runtime requirements include `psycopg[binary]`.
Create an empty PostgreSQL database with the required locale.
Give the application user access to this database and permission to create tables
in its selected schema. The default schema is `public`.
Use a schema that contains no tables.
Select PostgreSQL in each main INI file:

```ini
[appconf]
DATABASE_TYPE = postgres
POSTGRES_DB = mtw_postgres
```

Set the connection values in `instance/conf/cred/mtw.secrets.ini`:

```ini
[postgres]
POSTGRES_HOST = 127.0.0.1
POSTGRES_PORT = 5432
POSTGRES_SSLMODE = prefer
POSTGRES_USR = replace-with-database-user
POSTGRES_PWD = replace-with-database-password
```

Use `POSTGRES_SSLMODE = verify-full` with a trusted server certificate for
connections that require certificate and hostname verification.
The `prefer` default permits connections without TLS.
Private values are literal, including percent signs in passwords.
Keep `POSTGRES_DB` in the main INI file. Its default is `mtw`.
The loader ignores private `POSTGRES_DB` values.
PostgreSQL usernames use ordinary case-sensitive comparisons.
Timestamps and report months use UTC, independent of the server session timezone.

Initialization creates tables, indexes, and the UTC revision in one transaction.
The historical local-time migration supports SQLite and MSSQL only.
Do not use it to import or convert a PostgreSQL database.

### Worker authentication (optional)

For optional basic authentication, set both `API_AUTH_BASIC_USER` and
`API_AUTH_BASIC_PWD` in the private INI file's `[worker]` section.
Leave both empty to disable basic authentication. Worker token authentication remains active.
Remove old basic-authentication credentials from the main INI file.
Both processes load these credentials. The worker does not load MSSQL or PostgreSQL credentials.

## Run tests and formatting checks

Install the development dependencies and activate the virtual environment.
Run each command separately from `flask-app/`:

| Check | Command |
| --- | --- |
| Unit tests | `python -m pytest tests/unit -q` |
| Worker unit tests | `python -m pytest tests/unit/worker -q` |
| Python formatting | `python -m black --check src tests` |
| Python lint | `python -m flake8 src tests` |
| HTML Jinja lint | `python -m djlint src/application/templates --profile=jinja --lint` |
| JavaScript formatting | `python format_javascript.py --check` |

For a focused test, select the affected module under `tests/unit/`.
Unit tests block external service calls. Worker tests require no live configuration
or database. Security tests use a temporary SQLite database.

To apply JavaScript formatting, run `python format_javascript.py`.
After repairing HTML lint errors, format each changed template with
`python -m djlint <template_path> --profile=jinja --reformat`.

Do not run djLint on `.sparql` files. After changing a SPARQL template, run:

```
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```

## Complete Docker installation

This mode runs the web application, worker, and Jena/Fuseki in separate Linux
containers. It uses SQLite for the management database. It requires Docker Desktop
with Linux containers on Windows, or Docker Engine with Compose v2 on Linux.
You do not need Git, Python, Java, or Jena on the host.
The web endpoint uses local HTTP and binds to loopback. This is an evaluation
installation. Use a separate deployment with a trusted HTTPS proxy for production.

### Get the installation files

Create an empty installation directory and open a terminal in it.
Download `compose.install.yaml` and `docker/install.env.example` from the same
published MTW revision. Save the environment example as `.env` beside the Compose file.
For example, after these files are published on `main`, use PowerShell:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -OutFile compose.install.yaml
Invoke-WebRequest https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/docker/install.env.example -OutFile .env
```

On Linux, use:

```bash
curl -fL https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/compose.install.yaml -o compose.install.yaml
curl -fL https://raw.githubusercontent.com/filak/MTW-MeSH/main/flask-app/docker/install.env.example -o .env
```

For a repeatable installation, set `MTW_SOURCE_CONTEXT` in `.env` to the Git URL
with a published tag or full commit hash, followed by `:flask-app`.
Compose fetches that source during the image build. It builds `mtw-mesh:app` and
`mtw-mesh:fuseki`. Do not replace `.env` when upgrading an existing installation.
To test unpublished changes from a local checkout, copy `docker/install.env.example`
to `.env.install`, set `MTW_SOURCE_CONTEXT=.`, and run from `flask-app/`.
Add `--env-file .env.install` after `docker compose` in each command below.
This keeps the installation settings separate from an existing development `.env`.
Remote builds require the selected revision to contain these Docker files.

### Configure storage and MeSH

Edit `.env`. Set the release year, target language, and target namespace.
Set `MTW_MESH_URL` to the official English RDF download URL. Alternatively, put a
local `.nt` or `.nt.gz` file in the input folder and set `MTW_MESH_FILE=/input/FILENAME`.
The local file takes precedence. Set `MTW_MESH_SHA256` to verify its SHA256 if available.
Set `MTW_SOURCE_NS` to match the resource URIs in the RDF. Do not change namespaces
for an existing translation without reviewing its resource references.
After initialization, edit the host `instance/conf/mtw-docker.ini` to change
application settings. Environment defaults do not replace existing settings.

| Host or Docker storage | Container path | Contents |
| --- | --- | --- |
| Host `mtw-data/instance/` | `/app/instance` | Configuration, private keys, resources, caches, sessions, shared locks, and exports |
| Named volume `MTW_SQLITE_VOLUME` | `/app/instance/db` | Live SQLite; overlays the host `instance/db` directory |
| Host `mtw-data/input/` | `/input`, read-only | Local RDF inputs |
| Host `mtw-data/backups/` | `/backups` in tools | Portable backup sets and restore inputs |
| Named volume `MTW_DATA_VOLUME` | `/data` in Fuseki | Live RDF and Lucene index |

Use `MTW_INSTANCE_DIR`, `MTW_INPUT_DIR`, and `MTW_BACKUP_DIR` to change the host paths.
Use forward slashes in Windows paths, for example `D:/MTW/backups`.
Use a dedicated instance directory. Do not share it with a running host installation.
On Linux, set `MTW_UID` and `MTW_GID` to the directory owner's numeric IDs.
Setup assigns instance and volume files to these IDs. Web, worker, and Fuseki run
with these IDs. Both application containers share exports and temporary locks.
Only the web application opens SQLite during normal operation.

### Clean installation and startup

```
docker compose -f compose.install.yaml up --build -d --wait --wait-timeout 1800
```

Compose downloads and validates the English RDF, loads a new store, builds the text
index, and initializes a new UTC SQLite database. It seeds missing instance files.
It generates administrator credentials and worker keys once. Existing databases,
configuration, and keys are retained. Incomplete data volumes are rejected.
The first load can take more than 30 minutes. If the wait command times out, check
`docker compose -f compose.install.yaml logs rdf-init app-init` before taking action.
Do not delete a volume while its loading operation is running.

Read the initial password from the host file
`mtw-data/instance/conf/cred/docker-initial-admin-password.txt`.
The default login is `admin`, or the configured `MTW_ADMIN_LOGIN`.
Use the administrator option on the login form.
Keep this file private. The password is not printed in container logs.
Open <http://127.0.0.1:5900/mtw/>. Use the configured `MTW_WEB_PORT` if changed.
The worker is accessible only inside the Compose network.
Worker token authentication remains enabled. Only the local HTTP web launcher uses `--relax`.
Fuseki is available at <http://127.0.0.1:3030/mesh/> without an administration GUI.
Normal startup does not reload RDF, migrate databases, or reset credentials.
If an existing instance is missing its SQLite file, startup stops instead of creating a replacement.

### Back up the complete installation

Stop writers and Fuseki. Then run the backup job with an unused name:

```
docker compose -f compose.install.yaml stop web worker fuseki
docker compose -f compose.install.yaml run --rm rdf-tools backup --name before-update
docker compose -f compose.install.yaml up -d --wait
```

The host `mtw-data/backups/before-update/` directory contains `management.db`,
`fuseki.nq.gz`, `translation.nt.gz`, configuration and resource snapshots, RDF
metadata, and a checksum manifest. It includes administrator keys and
`conf/pid_counter.json`. The SQLite copy is integrity-checked.
The translation file contains default-graph triples with MTW translation predicates.
The full N-Quads dump retains all graphs and predicates.
The backup job holds the Fuseki volume lock and refuses an existing backup name.
It publishes the directory only after all components succeed.
Caches, sessions, temporary locks, and generated exports are not included.
Protect backup directories because they contain private configuration and keys.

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

Restore verifies checksums and refuses an existing installation.
It preserves rows, password hashes, namespaces, audit records, keys, and the counter.
It adapts the copied INI to Docker service addresses and SQLite.
For a native installation, supply its individual backup files instead:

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

Use Docker Desktop with Linux containers on Windows, or Docker Engine on Linux.
Install Git and Docker Compose v2. Start Docker before running the commands below.
You do not need to install Java, Jena, or Python on the host to run Fuseki.
The Docker build requires files from this repository.
The image and Compose project are named `mtw-mesh`.
The image includes Python 3.12, Java 21, Jena 5.6.0, and Fuseki 5.6.0.
The build checks the Jena archives against their published SHA512 checksums.

This development mode runs Jena/Fuseki in Docker. Run web and worker separately on the host
with the development commands above. Keep SQLite on the host, or use the existing
MSSQL or PostgreSQL backend. Fuseki does not contain the management database.

For a clean English-only installation, follow [Development](#development).
The procedures below cover Docker configuration, restore, update, and backups.
Run all Docker commands from the repository's `flask-app/` directory.

### Docker configuration and image build

If `.env` does not exist, copy `.env.example` to `.env`.
If `.env` already exists, keep its settings.
On PowerShell, copy the file with:

```powershell
Copy-Item .env.example .env
```

On Linux, use:

```bash
cp .env.example .env
```

Build the local `mtw-mesh` image:

```
docker compose build
```

The first build downloads Java, Python, and the Jena distributions.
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

For a clean installation, use [Development](#development).
For existing data, follow **Restore an existing installation** or
**Update the official annual MeSH RDF** below.
Then follow **Start, validate, and switch**.

For `clean` or `update`, you can replace `--mesh /input/mesh2026.nt.gz` with
`--url https://YOUR-OFFICIAL-SOURCE/mesh2026.nt.gz`.
Use the exact official download URL. URLs must use HTTPS and contain no credentials.
Add `--mesh-sha256 EXPECTED_SHA256` to verify the compressed input before loading.
The operation records the input SHA256 and release year in `/data/ready.json`.

### Restore an existing installation

Stop the web application, worker, and other writers before taking backups.
Take a consistent RDF dump and a matching management database backup.
Retain the matching MTW configuration, namespaces, private administrator file,
and custom concept counter from the configured temporary directory.
Use copies for evaluation. Keep the original installation unchanged.

Put the RDF dump and SQLite backup in `MTW_INPUT_DIR`.
Restore into a fresh `MTW_DATA_VOLUME` and an unused SQLite filename:

```
docker compose run --rm tools restore --backup /input/mesh-backup.nq.gz --management-db /input/mtw-backup.db --management-name mtw-evaluation.db
```

Restore accepts RDF formats understood by Jena, including `.nt`, `.nt.gz`,
`.nq`, and `.nq.gz`. N-Quads retain named graphs.
Raw TDB directories are not supported. Export them with the compatible Jena tools first.
The operation loads the dump and rebuilds the text index.
For SQLite, it uses the backup API and checks database integrity.
It refuses an existing destination file. It does not initialize or migrate the database.
Set `SQLITE_DB = mtw-evaluation` in the selected main INI.
Follow the UTC migration procedure above if the restored database requires conversion.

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

The operation uses `src/tools/mesh-nt2trx.py` to extract triples with predicates
in `http://www.medvik.cz/schema/mesh/vocab/#`.
This extraction requires an N-Triples backup. It stops if no translation triples exist.
For N-Quads or installations with additional translation predicates, prepare and
review a translation export with compatible Jena tools instead.
Supply that export with `--translations /input/translation.nt.gz` in place of `--backup`.
The export must contain every translation triple that the installation needs.
You can also use an extraction made with the standalone splitter.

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
The development service enables the Fuseki GUI at <http://127.0.0.1:3030/>.
It allows anonymous administration access and publishes the port only on host loopback.
Use this mode only for local development.
Keep dataset preparation in the `clean`, `restore`, and `update` tools.
Do not use the GUI to create or delete datasets managed by these tools.
The complete Docker installation keeps the server without the GUI.
If the dataset is already prepared, rebuild the image and recreate the service
to enable the GUI. Keep the same `.env` and `MTW_DATA_VOLUME`:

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

The smoke test uses synthetic RDF and SQLite data. It creates uniquely named
test containers and volumes, then removes them. It checks all preparation modes,
English and translated text search, named graph restoration, SQLite preservation,
volume locking, and restart persistence. It does not use the installation's datasets.

To verify the complete installation after building both images, run:

```
python tests/docker_install_smoke.py
```

This test starts the actual web and worker services. It checks first installation,
repeated startup, private credentials, backup, restore, and annual updates with
synthetic data. It removes its disposable volumes and containers.

## Deploy the application on Linux with Docker

The Fuseki setup above is intended for local development and evaluation.
Linux deployment of the full application with Docker is possible.
Follow the [Docker deployment guide](https://github.com/filak/MTW-MeSH/wiki#docker).
See also the [Flask deployment documentation](https://flask.palletsprojects.com/en/stable/deploying/#deployment).
Run the web application and worker as separate processes.

## Build and deploy on Windows

Install the development dependencies. Run the build from `flask-app/`:

```powershell
.\!!build__dist_pyinstaller.bat
```

The build writes executables to `dist/` and standalone tools to `dist/tools/`.
It copies resources, templates, static files, and the database schema script.
It does not copy local databases, configuration files, or secrets.

Prepare `dist/instance/conf/mtw-dist.ini` from `instance/conf/mtw-dist.ini`.
Provision private configuration and the database under `dist/instance/`.
For a new installation, run `init-database.exe --config conf/mtw-dist.ini`
and `set-mtw-admin.exe` with the arguments shown above from `dist/`.
For an existing database, use `migrate-database.exe` with the selected production INI.

Run `mtw-worker.exe` and `mtw-server.exe` from `dist/` in separate processes.
Both use `conf/mtw-dist.ini` by default, relative to `instance/`.
The default worker address is `http://127.0.0.1:5903/`.
The default web address is `http://127.0.0.1:5900/mtw/`.
Keep `WORKER_HOST` consistent with the worker port.

In production, enable CSRF protection and secure session and CSRF cookies.
Allow web access only through a trusted reverse proxy that replaces forwarded
client address and scheme headers. Verify Windows packages before deployment.
See the [Windows service installation guide](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows).
