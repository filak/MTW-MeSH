# Database configuration

SQLite is the default backend. The default file is `instance/db/mtw.db`.
Set `[appconf] SQLITE_DB` to select another filename.

Before production upgrades, stop writers, back up, and test on a restored copy.
Startup validates the schema without creating or altering tables.
Changing `DATABASE_TYPE` selects a database; it does not transfer data.
Initialize each new database once with `src/init-database.py`.

## UTC database migration

Version **1.8+** requires an explicit Alembic migration of existing databases.
New databases already use UTC. Do not bypass conversion with `alembic stamp`.

Set the historical source timezone in the selected main INI file:

```ini
[appconf]
TIMEZONE = Europe/Prague
```

If `TIMEZONE` is absent or empty, the migration uses the local machine timezone.

1. Stop all database writers, including the web application and administration tools.
2. Take a consistent backup and verify that it restores.
   SQLite `--upgrade` also creates and integrity-checks
   `<database filename>.pre-utc-<UTC timestamp>-<unique suffix>.bak` beside the database.
   In the complete Docker installation, `MTW_SQLITE_BACKUP_DIR=/backups/db`
   sends this file directly to the host `instance/_data/backups/db/` directory.
   It logs the path and stops if backup creation or validation fails.
   Retain this backup for rollback. Validation-only runs and databases already at
   the UTC revision create no backup. Other backends require a manually verified backup.
3. Rehearse on a restored copy.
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

## MSSQL configuration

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

Keep `MSSQL_DB` in each main INI (default `mtw`) and all other `MSSQL_*` values
in the shared private `[mssql]` section. Move misplaced settings; the loader ignores them.
For connection failures, follow the console checklist. Do not initialize an existing database.

## PostgreSQL configuration

Runtime dependencies include `psycopg[binary]`.
Create an empty database with the required locale. Give the application user access
and permission to create tables in an empty schema (default `public`). Set each main INI:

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
Keep `POSTGRES_DB` in the main INI (default `mtw`); private values are ignored.
Usernames use case-sensitive comparison. Timestamps and report months use UTC.

Initialization creates tables, indexes, and the UTC revision in one transaction.
The historical local-time migration supports SQLite and MSSQL only.
Do not use it to import or convert a PostgreSQL database.

## Worker authentication (optional)

For basic authentication, set both `API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD`
in the private INI's `[worker]` section. Remove old values from the main INI.
Leave both empty to disable basic authentication. Token authentication stays active.
Both processes load these values. The worker does not load database credentials.
