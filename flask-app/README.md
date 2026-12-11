# MTW-MeSH web application

MTW-MeSH supports translation of English MeSH into configured target languages.
See [specs/PROJECT.md](specs/PROJECT.md) for development and operations constraints.

> This project uses LLM assisted programming tools.

## Development

Use Python 3.12, Git, and Apache Jena/Fuseki with a compatible Java runtime.
Load the MeSH datasets as described in the [project wiki](https://github.com/filak/MTW-MeSH/wiki).
SQLite is the default relational database. MSSQL and PostgreSQL are also supported.

Run the following commands in PowerShell.

1. Clone the repository and create the virtual environment:

   ```powershell
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH\flask-app
   py -3.12 -m venv venv
   .\venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   ```

   For runtime dependencies only, use `requirements_mtw.txt`.

2. Edit [instance/conf/mtw.ini](instance/conf/mtw.ini).
   Set the target language, namespaces, dataset, and SPARQL endpoint etc.

3. For a new installation, initialize the configured database:

   ```powershell
   python src/init-database.py --config conf/mtw.ini
   ```

   The command refuses existing SQLite files and server databases that contain tables.
   For an existing installation, follow the [UTC migration procedure](#utc-database-migration).
   Configure MSSQL or PostgreSQL below before initialization.

4. Create the administrator configuration. Replace both placeholder values:

   ```powershell
   python src/set-mtw-admin.py --login 'ADMIN_LOGIN' --pwd 'ADMIN_PASSWORD'
   ```

   This command writes `instance/conf/mtw-admin.tmp`, including authentication keys.
   Keep this file private. Run the command again only to reset credentials and keys.

5. Start the worker and web application in separate terminals.
   Activate the virtual environment in each terminal. Run from `flask-app/`:

   ```powershell
   python src/run-worker-dev.py
   ```

   ```powershell
   python src/run-server-dev.py
   ```

   Open <http://127.0.0.1:5900/mtw/>.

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

   ```powershell
   python src/migrate-database.py --config conf/mtw.ini
   ```

5. Apply the migration explicitly:

   ```powershell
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

### Worker authentication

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

```powershell
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```

## Deploy on Linux with Docker

Linux deployment with Docker is possible.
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
The default worker address is `http://127.0.0.1:55933/`.
The default web address is `http://127.0.0.1:55930/mtw/`.
Keep `WORKER_HOST` consistent with the worker port.

In production, enable CSRF protection and secure session and CSRF cookies.
Allow web access only through a trusted reverse proxy that replaces forwarded
client address and scheme headers. Verify Windows packages before deployment.
See the [Windows service installation guide](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows).
