# MTW management CLI reference

For complete tasks, use [Windows deployment](windows.md),
[native RDF tasks](rdf.md), [maintenance and recovery](operations.md), or
[Docker operations](docker.md).

Use the same `mtw` command on Windows, Linux, and inside containers.
For a Python installation, use Python 3.12.
Install Java 21 and matching Jena/Fuseki 5.6.0 for native RDF commands.
Database and instance commands do not require Java. Install the database driver required
by the selected backend. Docker includes these runtime components.

## Install with pip

Create and activate a Python 3.12 virtual environment. From the repository, run:

```text
python -m pip install .
mtw --help
```

For development, install `requirements_dev.txt`, then run `python -m pip install -e .`.
Use `python -m mtw` if `mtw` is not on `PATH`.
See [pip local installation](https://pip.pypa.io/en/stable/topics/local-project-installs/).

## Use the Windows executable

The 1.8.0 Windows distribution includes `mtw.exe`.
It does not require a separate Python installation.
From the package directory, run `.\mtw.exe --help` in PowerShell.
Add the package directory to `PATH` to use the `mtw` examples in this reference.
For installation and service setup, follow [Windows deployment](windows.md).
Java, Jena, Fuseki, and external database drivers remain separate prerequisites.

## Select configuration

Use `--instance-dir PATH` or `MTW_INSTANCE_DIR`. The default is `instance` in the
current directory. Use an absolute path for scheduled tasks and production services.
Use `--config PATH` or `MTW_CONFIG` to select the main INI. The default is
`INSTANCE/conf/mtw.ini`. `MTW_INSTALL_CONFIG` remains a compatibility alias.
Explicit CLI paths are relative to the current directory. Paths from INI settings
are relative to the selected INI directory. Common options can follow a subcommand.

Resolve values in this order: CLI argument, environment variable, INI value, default.
Use `--set SECTION.OPTION=VALUE` to override a public INI setting for one command.
For example, `--set sparqlconf.SPARQL_HOST=http://127.0.0.1:3030/` selects a local endpoint.
Never put credentials in `--set`, shell arguments, or the main INI.
Keep private settings in `INSTANCE/conf/cred/mtw.secrets.ini`.
For native commands, use the INI or environment variables instead of `.env`.

| CLI option | Environment | INI `[management]` | Default |
| --- | --- | --- | --- |
| `--data-dir` | `MTW_DATA_DIR` | `DATA_DIR` | `INSTANCE/rdf` |
| `--backup-dir` | `MTW_BACKUP_DIR` | `BACKUP_DIR` | `INSTANCE/_data/backups` |
| `--management-dir` | `MTW_MANAGEMENT_DIR` | `MANAGEMENT_DIR` | `INSTANCE/db` |
| `--jena-home` | `JENA_HOME` | `JENA_HOME` | `./jena` |
| `--fuseki-home` | `FUSEKI_HOME` | `FUSEKI_HOME` | `./fuseki` |
| `--fuseki-base` | `FUSEKI_BASE` | `FUSEKI_BASE` | Fuseki default runtime directory |
| `--assembler` | `MTW_ASSEMBLER` | `ASSEMBLER` | Packaged Jena 5 assembler |
| `--java` | `MTW_JAVA` | `JAVA` | `java` on `PATH` |

`JENA_HOME` selects the Jena distribution that contains `lib/`.
`FUSEKI_HOME` selects the Fuseki distribution that contains `fuseki-server.jar`.
`FUSEKI_BASE` selects the Fuseki runtime directory.
The CLI passes the selected runtime directory to the server process.
For `rdf serve --ui`, it uses a separate `mtw-dev/` directory under the selected
base. Without an explicit base, the development UI uses `DATA_DIR/fuseki-dev`.
The service's `shiro.ini` remains unchanged.
The CLI does not use `MTW_JENA_HOME` or `JENAROOT`.
Select RDF database and index paths through the assembler as described below.

For standalone Fuseki, select the service's assembler in the main INI:

```ini
[management]

### Uncomment these if running Fuseki as standalone service (Windows)
ASSEMBLER = mesh.ttl
ASSEMBLER_PATHS = true
```

`ASSEMBLER` is relative to the selected INI directory. Database and index paths
inside the assembler are relative to the command's working directory.
Prefer absolute storage paths for services.
`ASSEMBLER_PATHS` also accepts `MTW_ASSEMBLER_PATHS`, `--assembler-paths`, and
`--no-assembler-paths`, with the standard configuration precedence.
`--set management.ASSEMBLER_PATHS=true` overrides the environment for one command.
The setting applies to `mtw rdf` commands and `mtw backup`.
Other commands do not require access to the assembler.
Standalone mode overrides `DATA_DIR` and `MTW_DATA_DIR`. Do not combine it with
`--data-dir`. Without this mode, `--assembler` selects a template and
`--data-dir` selects the storage root.

`mtw rdf serve`, `mtw rdf backup`, and `mtw backup` accept an existing standalone
TDB2 store without `ready.json`. The CLI does not add preparation metadata to
that store. Bundle metadata records an unknown year and source namespace when
preparation metadata is unavailable. Jena validates the database when it opens it.
Serving also requires an existing Lucene index at `text:directory`.
A `preparing` marker blocks these commands until the incomplete preparation is
resolved. `mtw rdf ensure` requires recorded year and source-namespace metadata
to retain an existing store. It does not reload an unmarked standalone store.
New preparation still requires unused database and index directories.
The CLI preserves the source assembler and existing data.
Use PowerShell or the service manager to stop and start standalone services.

Use `MANAGEMENT_DIR` only when RDF tools need a separate SQLite mount.
Instance and database commands use the configured SQLite filename in `INSTANCE/db`.

Set RDF input values in `[rdf]`: `MESH_FILE`, `MESH_URL`, and `MESH_SHA256`.
Existing `[docker]` aliases remain valid. Conflicting aliases fail validation.
Use `--mesh`, `--url`, and `--mesh-sha256`, or their `MTW_MESH_*` environment values,
to override these settings. A selected file suppresses the configured download URL.
The explicit `--url` option overrides a configured file.
The year comes from `--year`, `MTW_YEAR`, or `[appconf] TARGET_YEAR`.
The source namespace comes from `--source-ns`, `MTW_SOURCE_NS`, or `[sparqlconf] SOURCE_NS`.

Use `--host`, `--port`, and app `--prefix` for serving and health commands.
Their defaults are loopback, the existing service ports, and app prefix `mtw`.
Environment/INI names are `MTW_APP_BIND`/`APP_BIND`, `MTW_WORKER_BIND`/`WORKER_BIND`,
`MTW_APP_PORT`/`APP_PORT`, `MTW_WORKER_PORT`/`WORKER_PORT`, and `MTW_APP_PREFIX`/`APP_PREFIX`.
`MTW_WEB_PREFIX` is a compatibility fallback. Fuseki uses `MTW_FUSEKI_PORT`/`FUSEKI_PORT`.

Default ports are `5900` for the app, `5903` for the worker, and `3030` for Fuseki.
The app's default prefix is `/mtw/`. App and worker commands accept `--threads`
(default `4`), `--debug`, and `--relax`. App also accepts `--fqdn`.
Use `--relax` only for local HTTP app evaluation; it bypasses worker authentication
when supplied to the worker. Keep the worker's `--relax` option disabled.
For production, set `[worker] API_STATUS = private` explicitly in both selected
main INI files. The loader falls back to `public` when the setting is absent.
Use [the proxy guide](reverse-proxy.md) for app HTTPS settings.

Public environment overrides also include `MTW_CSRF_COOKIE_SECURE`,
`MTW_DEV_DISABLE_CSRF`, `MTW_SESSIONS` (JSON), `MTW_WORKER_HOST_URL`,
`MTW_API_STATUS`, `MTW_SPARQL_HOST`, and `MTW_SPARQL_DATASET`.
The native Fuseki serve command accepts a port but no bind-address option.
Restrict its network access with host or container networking rules.
For native Java options, set the standard `JDK_JAVA_OPTIONS` environment variable
before starting the command. Keep `[management] JAVA` as the executable path,
without option arguments. See [native Java memory](rdf.md#native-java-memory)
for the heap setting and [Windows services](windows.md#install-windows-services)
for service environments.

## Commands

| Command | Purpose |
| --- | --- |
| `mtw instance prepare` | Copy missing public defaults. Create input and backup directories. |
| `mtw instance validate` | Validate installation configuration without migrating data. |
| `mtw instance init` | Initialize a new SQLite installation or validate an existing installation. Preserve keys and counter. |
| `mtw database init` | Initialize an empty selected SQLite, MSSQL, or PostgreSQL database. |
| `mtw database migrate [--upgrade] [--vacuum]` | Validate or explicitly apply Alembic revisions. |
| `mtw instance set-admin --login NAME` | Explicitly replace administrator credentials and application keys. Prompt for the password. |
| `mtw instance backup-sqlite [--name NAME.bak]` | Create an integrity-checked SQLite backup. |
| `mtw instance restore-sqlite --database FILE` | Restore SQLite into an unused configured filename. |
| `mtw instance restore --bundle DIRECTORY` | Verify and restore a matching portable SQLite/instance set. Restore RDF separately. |
| `mtw instance update-year --year YEAR` | Explicitly update year history and clear derived caches. |
| `mtw rdf clean --year YEAR --mesh FILE` | Load English RDF into unused storage and build the index. |
| `mtw rdf restore --backup FILE` | Restore all RDF graphs into unused storage. |
| `mtw rdf ensure` | Keep a matching prepared dataset; otherwise initialize unused RDF storage. |
| `mtw rdf backup [--name NAME.nq.gz]` | Dump all graphs from a stopped RDF store. |
| `mtw rdf update --year YEAR --mesh FILE --translations FILE` | Combine new English RDF with retained translations. |
| `mtw rdf serve [--ui]` | Serve completed RDF storage. Use the anonymous UI only on loopback. |
| `mtw app`, `mtw worker` | Start separate existing Flask/Waitress services. |
| `mtw app-health`, `mtw worker-health`, `mtw fuseki-health` | Check existing service endpoints. Fuseki uses `/$/ping`. |
| `mtw backup [--name NAME]` | Create a matching SQLite, RDF, configuration, resource, and key bundle. |

`mtw backup` includes the full dataset as `fuseki.nq.gz` and default-graph
translation triples as `translation.nt.gz`. For MTW 1.8.0 annual updates, pass
that translation file to `mtw rdf update --translations`. Separate execution
of the legacy `mesh-nt2trx.py` tool is not required.

`mtw rdf update --backup FILE` extracts translations from a full Fuseki backup.
It accepts `.nq`, `.nq.gz`, `.nt`, and `.nt.gz` files and selects only
`http://www.medvik.cz/schema/mesh/vocab/#` predicates. For N-Quads, it selects
only the default graph. Named graphs and old English triples are not imported.
Use exactly one of `--backup` and `--translations`.
`mtw rdf restore --backup FILE.nq.gz` restores a full dataset without this splitter.
Use N-Quads backups to preserve named graphs. Use native backend backup and restore
procedures for MSSQL and PostgreSQL. Portable bundles currently require SQLite.
Do not treat backend selection as data conversion.

For explicit instance restore, use `--database FILE --config FILE --admin FILE --counter FILE`.
This operation uses the selected `--config` path as both the source and output INI.
First copy the source INI to `NEW-INSTANCE/conf/restore.ini` and select that copy.
Do not pass the original backup INI. Do not precreate `conf/mtw.ini` in the fresh
destination: restore refuses an instance that already contains that file.
Keep selecting `restore.ini` in subsequent commands. For bundle restore, omit
`--config` to restore the bundled main INI into the new instance's `conf/mtw.ini`.
`--password-file FILE` can supply a private administrator password for `set-admin`
without placing it in the command line.

## Native workflow

Use the same commands in PowerShell and a Linux shell. Replace example absolute paths.

```text
mtw instance prepare --instance-dir INSTANCE
mtw instance validate --instance-dir INSTANCE
mtw rdf clean --instance-dir INSTANCE --year 2027 --mesh INPUT.nt.gz --jena-home JENA --fuseki-home FUSEKI
mtw instance init --instance-dir INSTANCE
```

Review `INSTANCE/conf/mtw.ini` after preparation and before validation.
Read the generated initial password from the private file reported by initialization.
An existing installation retains the legacy filename `docker-initial-admin-password.txt`.
Start `mtw rdf serve`, `mtw worker`, and `mtw app` in separate processes.
Use a service manager for native production. For local HTTP evaluation only, use
`mtw app --relax`. Keep worker authentication enabled. Use a trusted HTTPS proxy
and secure cookies for production.

## Docker and remote workflow

Use the `mtw` service for management commands. It runs the same subcommands as native `mtw`:

```text
docker compose -f compose.install.yaml stop app worker fuseki
docker compose -f compose.install.yaml run --rm --no-deps mtw backup --name before-upgrade
docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate
docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate --upgrade
docker compose -f compose.install.yaml up -d --wait
```

Validation must succeed before applying a migration. Check the retained backup.
For read-only checks in running containers, use `docker compose exec -T SERVICE mtw COMMAND`.
Do not run offline storage operations with `exec` against the active Fuseki process.
The development Compose file runs only Fuseki. Stop the host app and worker separately.

For remote Docker, configure a standard authenticated Docker context. Use the same
Compose project and absolute daemon-host storage paths for every command:

```text
docker --context production compose -f compose.install.yaml run --rm --no-deps mtw database migrate
```

Put inputs and bind-mount directories on the remote Docker host.
See [Docker contexts](https://docs.docker.com/engine/manage-resources/contexts/)
and [bind mounts](https://docs.docker.com/engine/storage/bind-mounts/).

## Database upgrades and recovery

For legacy MTW data, stop all writers and retain matching management/RDF backups,
configuration, private settings, administrator keys, and `pid_counter.json`.
Create `conf/cred/mtw.secrets.ini` from the new `conf/cred/mtw.secrets.example.ini` template.
Move applicable private settings from the legacy configuration into the new file.
Restore into unused destinations. Do not initialize a replacement database.
Set the historical `TIMEZONE`, validate with `mtw database migrate`, then apply
`mtw database migrate --upgrade`. Run `mtw instance init` only after migration
to validate the restored installation. Use [the native Windows upgrade guide](windows-legacy-upgrade.md)
or [the legacy Docker upgrade guide](docker-legacy-upgrade.md) for the applicable deployment.

Follow [UTC database migration](database.md#utc-database-migration) for historical data.
For server databases, verify a backend-native backup before upgrading.
Use `--vacuum` only with SQLite and `--upgrade`.
If compaction fails, the migration remains applied. Restore matching backups for rollback.

An old installation without its counter needs a separately reviewed counter-recovery
procedure. The CLI refuses to invent an empty counter for an existing database.
Do not reset administrator keys unless the upgrade procedure explicitly requires it.

Stop the MTW app, worker, legacy launchers, and external writers before offline commands.
All backup commands refuse to run while the CLI app or worker is running.
The CLI app and worker cannot start until the backup finishes.
Stop Fuseki before `mtw backup` or `mtw rdf backup`.
Use local storage. Do not use network filesystems or delete persistent OS lock files.
If `_lockdb.lock` remains after abrupt termination, confirm that no operation or writer
is running before removing that maintenance flag. Never remove an active lock.

Failed RDF preparations remain incomplete. Select fresh storage before retrying.
Restore and backup refuse existing destinations. Protect backups because they include
private configuration and keys. On Windows, restrict instance and backup ACLs to
the service account and administrators; POSIX permission bits do not configure ACLs.
Keep previous storage for rollback.

Exit codes are `0` for success, `1` for an operation failure, `2` for invalid syntax,
and `130` for interruption. Logs use standard output/error and do not print passwords.
