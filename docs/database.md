# Database configuration

For matching instance and RDF snapshots, use
[maintenance and recovery](operations.md). For container commands, use
[Docker operations](docker.md#back-up-and-restore-the-complete-installation).

SQLite is the default backend. The default file is `instance/db/mtw.db`.
Set `[appconf] SQLITE_DB` to select another filename.

Before production upgrades, stop writers, back up, and test on a restored copy.
Changing `DATABASE_TYPE` selects a database; it does not transfer data.
Initialize each new database once with `src/init-database.py`.

## UTC database migration

Version **1.8+** requires an explicit Alembic migration of existing databases.
New databases already use UTC. For existing databases, validate with
`mtw database migrate`, then apply the conversion with `mtw database migrate --upgrade`.

Set the historical source timezone in the selected main INI file:

```ini
[appconf]
TIMEZONE = Europe/Prague
```

If `TIMEZONE` is absent or empty, the migration uses the local machine timezone.

1. Stop all database writers, including the MTW app and administration tools.
2. Take a consistent backup and verify that it restores.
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

Use `--vacuum` only for SQLite. Omit it for MSSQL.
Retain the SQLite `.pre-utc-*.bak` file reported by the migration.
In Docker, find it in `instance/_data/backups/db/`.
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
in the shared private `[mssql]` section.
For connection failures, follow the console checklist. Keep the existing database and its data.

## PostgreSQL configuration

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

For verified TLS, set `POSTGRES_SSLMODE = verify-full` and configure a trusted
server certificate. See [PostgreSQL SSL settings](https://www.postgresql.org/docs/current/libpq-ssl.html).
Keep `POSTGRES_DB` in the main INI (default `mtw`).
The historical local-time migration supports SQLite and MSSQL only.
Use PostgreSQL-native backup and restore tools to transfer PostgreSQL data.

## Standard management CLI

Use `mtw database init` for an empty configured database.
Use `mtw database migrate` to validate an existing database.
Use `mtw database migrate --upgrade` to apply the supported Alembic revisions.
Use `--vacuum` only with SQLite and `--upgrade`.
The existing `src/init-database.py` and `src/migrate-database.py` scripts remain available.
See [Management CLI](cli.md) for instance paths and Docker execution.
