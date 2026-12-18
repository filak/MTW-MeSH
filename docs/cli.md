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

| File in `INSTANCE/conf/` | Role | Operator action |
| --- | --- | --- |
| `mtw-dist.ini` | Public installation template supplied with the Windows package | Keep the supplied file unchanged. |
| `mtw.ini` | Active instance configuration for the MTW app, worker, and management commands | Review and edit this file for the deployment. |

Run `mtw instance prepare --instance-dir PATH` before configuring a new instance.
With `mtw.exe`, manually copy `conf/mtw-dist.ini` to `conf/mtw.ini` in the new
instance. Edit the copy before initialization. See [Windows setup](windows.md#prepare-a-new-installation).
Python package and Docker preparation create a missing `conf/mtw.ini` from the supplied defaults.
All installations preserve an existing `conf/mtw.ini`. After an upgrade, review new template
settings and apply the required changes to the active configuration.

### Required instance resources

These requirements apply to Windows, Linux, and Docker installations.
Check that `INSTANCE/conf/mesh_tree_top_<language>.json` exists for the configured
`TARGET_LANG`. Keep the supplied `mesh_tree_top_*.json` files and
`INSTANCE/conf/norm_chars_table.tsv.txt` in the instance configuration directory.

### Configuration paths and overrides

Use `--instance-dir PATH` or `MTW_INSTANCE_DIR`. The default is `instance` in the
current directory. Use an absolute path for scheduled tasks and production services.
Use `MTW_DATA_DIR` to select a separate data directory. If it is unset or empty,
the data directory is `INSTANCE/_data`. Relative environment paths start in the
current directory. This setting applies to imports, tool outputs, exports,
translation lookups, and default backups. Existing files are not moved.
Set the same value for management commands, standalone tools, the app, and the worker.
`MTW_DATA_DIR` does not select Fuseki storage. Use `FUSEKI_BASE` for that storage.
Use `--config PATH` or `MTW_CONFIG` to select the main INI. The default is
`INSTANCE/conf/mtw.ini`.
The Windows executable uses the same defaults and environment variables.
The Windows executable rejects `mtw-dist.ini` as the active server configuration.
If the selected INI is missing, app and worker startup fails with a preparation
instruction. Use `--config` to select an alternative INI explicitly.
Explicit CLI paths are relative to the current directory, except for RDF inputs
and standalone tool paths (see [RDF input filenames](#rdf-input-filenames) and
the [tools reference](../src/tools/README.md)). Paths from INI settings
are relative to the selected INI directory. Common options can follow a subcommand.
When migrating a legacy wrapper, change `--config conf/mtw.ini` to
`--config instance/conf/mtw.ini` from the package directory, or omit it
for the default instance. Absolute paths also work.

Resolve values in this order: CLI argument, environment variable, INI value, default.
Use `--set SECTION.OPTION=VALUE` to override a public INI setting for one command.
For example, `--set sparqlconf.SPARQL_HOST=http://127.0.0.1:3030/` selects a local endpoint.
Never put credentials in `--set`, shell arguments, or the main INI.
Keep private settings in `INSTANCE/conf/cred/mtw.secrets.ini`.
For native commands, use the INI or environment variables instead of `.env`.

| CLI option | Environment | INI `[management]` | Default |
| --- | --- | --- | --- |
| `--backup-dir` | `MTW_BACKUP_DIR` | `BACKUP_DIR` | `MTW_DATA_DIR/backups` |
| `--management-dir` | `MTW_MANAGEMENT_DIR` | `MANAGEMENT_DIR` | `INSTANCE/db` |
| `--jena-home` | `JENA_HOME` | `JENA_HOME` | `./jena` |
| `--fuseki-home` | `FUSEKI_HOME` | `FUSEKI_HOME` | `./fuseki` |
| `--fuseki-base` | `FUSEKI_BASE` | `FUSEKI_BASE` | Command's working directory |
| `--assembler` | `MTW_ASSEMBLER` | `ASSEMBLER` | `INSTANCE/conf/mesh.ttl` |
| `--java` | `MTW_JAVA` | `JAVA` | `JAVA_HOME`, then `java` on `PATH` |
| `--java-options` | None | `JAVA_OPTIONS` | Empty |

Select Java in this order: `--java`, `MTW_JAVA`, `[management] JAVA`,
`JAVA_HOME`, then `java` on `PATH`. For the first three settings, specify an
executable name or path without option arguments. Set `JAVA_HOME` to the JDK
directory. With `JAVA_HOME`, the CLI selects `bin/java.exe` on Windows or
`bin/java` on Linux. If the selected executable cannot run, the command fails.
It does not try a lower-priority setting.
Environment settings do not need matching entries in `[management]`.
The obsolete `[management] DATA_DIR` setting remains unsupported.

Set `[management] JAVA_OPTIONS` for JVM options used by all native RDF commands,
including Fuseki serving. For example:

```ini
[management]
#JAVA = c:/Programs/java/jdk21.0.13_1/bin/java.exe
JAVA_OPTIONS = --add-modules=jdk.incubator.vector -Xmx8g
```

Use `--java-options="--add-modules=jdk.incubator.vector -Xmx8g"` to replace the
INI value for one command. Use `--java-options=""` to disable configured options.
Use the `=` form when the value starts with `-`.
Separate options with spaces. Quote an argument that contains spaces, such as
`"-Dexample.path=C:/Program Files/example"`. Use forward slashes in Windows paths.
Options use shell-style quoting, but no shell expansion or execution occurs.
If the setting is absent, MTW adds no JVM options. For existing installations,
add `JAVA_OPTIONS = --add-modules=jdk.incubator.vector` to the active INI to
retain the previous vector-module setting. This does not make Java 11 compatible.

`JENA_HOME` selects the Jena distribution that contains `lib/`.
`FUSEKI_HOME` selects the Fuseki distribution that contains `fuseki-server.jar`.
`FUSEKI_BASE` selects the Fuseki runtime directory and the base for relative
triplestore and text index paths. All Jena commands use this directory as their
working directory and receive it through `FUSEKI_BASE`.
For `rdf serve --ui`, it uses a separate `mtw-dev/` directory under the selected
base, including when the base defaults to the command's working directory.
The service's `shiro.ini` remains unchanged.
The UI uses a generated assembler with absolute storage paths to retain the
selected triplestore and text index while using its separate runtime directory.
Select the dataset with `[sparqlconf] SPARQL_DATASET` in the main INI.

The default assembler is `INSTANCE/conf/mesh.ttl` in every deployment.
Explicit assembler overrides remain supported.

For standalone Fuseki, configure the main INI:

```ini
[management]

### Uncomment these if running Fuseki as standalone service (Windows)
ASSEMBLER = mesh.ttl
FUSEKI_BASE = ../fuseki
```

`ASSEMBLER` and the INI value of `FUSEKI_BASE` are relative to the selected INI
directory. Relative triplestore and text index paths inside the assembler use
`FUSEKI_BASE`. `SPARQL_DATASET` is authoritative. The assembler must contain
`tdb2:location "databases/<SPARQL_DATASET>"`,
`text:directory "indexes/<SPARQL_DATASET>"`, and a matching `fuseki:name`.
For `SPARQL_DATASET = mesh`, use `databases/mesh`, `indexes/mesh`, and `mesh`.
The CLI rejects mismatches before accessing storage. It does not edit the assembler.
Dataset names must start with an ASCII letter or digit. Remaining characters
can be ASCII letters, digits, underscores, hyphens, or periods.
Configure native services and maintenance commands with the same base directory.
CLI input and output paths remain relative to the command's original working directory,
except for [RDF input paths](#rdf-input-filenames) and
[standalone tool paths](../src/tools/README.md).
All `mtw rdf` commands and `mtw backup` validate the selected assembler against
`SPARQL_DATASET` and use the matching storage paths.
For example, `mtw --assembler instance/conf/mesh-custom.ttl rdf serve` selects a
custom assembler. Select one file for each operation. Wildcard selection is not supported.
Application, worker, health, and database commands do not require the assembler.

An assembler with year-specific or custom storage paths must match this layout
before use. For storage replacement and rollback, follow
[native RDF tasks](rdf.md) or [Docker operations](docker.md).

`mtw rdf serve`, `mtw rdf backup`, and `mtw backup` accept an existing standalone
TDB2 triplestore without `ready.json`. The CLI does not add preparation metadata to
that triplestore. Bundle metadata records an unknown year and source namespace when
preparation metadata is unavailable. Jena validates the triplestore when it opens it.
Serving also requires an existing Lucene index at `text:directory`.
A `preparing` marker blocks these commands until the incomplete preparation is
resolved. `mtw rdf ensure` requires recorded year and source-namespace metadata
to retain an existing triplestore. It does not reload an unmarked standalone triplestore.
New preparation requires unused triplestore and text index directories.
The CLI refuses nonempty storage unless `--retry` selects an incomplete CLI preparation.
See [RDF preparation retry](#rdf-preparation-retry).
The CLI preserves the source assembler and existing data.
For the replacement procedure, follow [Annual update](rdf.md#annual-update).

Use `MANAGEMENT_DIR` only when RDF tools need a separate SQLite mount.
Instance and database commands use the configured SQLite filename in `INSTANCE/db`.

Set the local MeSH input file with `[rdf] MESH_FILE`.
Existing `[docker]` aliases remain valid. Conflicting aliases fail validation.
Use `--mesh` or `MTW_MESH_FILE` to override `MESH_FILE`.
RDF preparation requires a local file. The CLI does not download MeSH data.
The year comes from `--target-year`, `MTW_TARGET_YEAR`, or `[appconf] TARGET_YEAR`.
The source namespace comes from `--source-ns`, `MTW_SOURCE_NS`, or `[sparqlconf] SOURCE_NS`.

### Server options

Use `--host`, `--port`, and app `--prefix` for serving and health commands.
Use `--threads` for the app and worker. The highest priority is the dedicated
CLI option, then `--set management.NAME=VALUE`, then `MTW_NAME`, then
`[management] NAME`, then the default.

| INI name | Default | Accepted value |
| --- | --- | --- |
| `APP_BIND`, `WORKER_BIND`, `FUSEKI_BIND` | `127.0.0.1` | Hostname or IP address. `FUSEKI_BIND` selects the health check host. |
| `APP_PORT`, `WORKER_PORT`, `FUSEKI_PORT` | `5900`, `5903`, `3030` | 1 to 65535 |
| `APP_PREFIX` | `mtw` | URL path. Use `/` for root. |
| `APP_THREADS`, `WORKER_THREADS` | `2` each | 1 to 256 |
| `APP_TRUSTED_PROXY` | Empty | One direct proxy IP address. See [HTTPS proxy](reverse-proxy.md). |
| `STARTUP_ATTEMPTS` | `5` | 1 to 60 attempts per dependency, including the first check |
| `STARTUP_INTERVAL` | `2` | 0 to 60 seconds between failed attempts |

Start Fuseki, then the worker, then the app. The app checks the database,
the worker root at `[worker] WORKER_HOST`, and `$/ping` under
`[sparqlconf] SPARQL_HOST`. Include the trailing slash on both base URLs.
These addresses must be reachable from the app. If you change a listener,
update its service URL too. Health requests use a three-second socket timeout.
If checks fail after the last attempt, the app exits with code `1`.
Correct the service address or start the missing service before retrying.

App `--fqdn` overrides `SERVER_NAME`. Only explicit `--debug` enables debug
mode. Keep it off in production. The servers disable reloading and traceback
exposure. Use Ctrl+C to stop a console process. Linux and Docker can use SIGTERM.
Use `--relax` only for local HTTP app evaluation; it bypasses worker authentication
when supplied to the worker. Keep the worker's `--relax` option disabled.
See [worker authentication](#worker-authentication) for public and private modes.
Use [the proxy guide](reverse-proxy.md) for app HTTPS settings.

Public environment overrides also include `MTW_CSRF_COOKIE_SECURE`,
`MTW_SESSIONS` (JSON), `MTW_WORKER_HOST_URL`,
`MTW_API_STATUS`, `MTW_SPARQL_HOST`, and `MTW_SPARQL_DATASET`.
The native Fuseki serve command accepts a port but no bind-address option.
Restrict its network access with host or container networking rules.
Native Java commands also accept JVM options through the standard `JDK_JAVA_OPTIONS`
environment variable. See [native Java memory](rdf.md#native-java-memory)
for the heap setting and [Windows services](windows.md#install-windows-services)
for service environments.

### Worker authentication

Set `[worker] API_STATUS` to `public` or `private`. Both processes reject an empty
or unknown value at startup.
If `[worker] API_STATUS` is absent, the worker API uses `public` mode.
This mode bypasses worker token and basic authentication. Use it only for local development.
For production, set `API_STATUS = private` in the selected main INI files for both processes.
Private mode requires worker token authentication through the generated `mtw-admin.tmp` keys.

Basic authentication is optional in private mode. To enable it, set both
`API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD` in `[worker]` in
`INSTANCE/conf/cred/mtw.secrets.ini`. Both processes must load the same credentials.
If both values are absent, basic authentication is disabled. A single value is invalid.
The private file is not required for worker authentication when both values are absent.
Other database backends can still require this file for database credentials.
Do not use the worker's `--relax` option in private mode.

## Commands

| Command | Purpose |
| --- | --- |
| `mtw instance prepare` | Copy missing public defaults. Create input and backup directories. With `mtw.exe`, create `conf/mtw.ini` manually after preparation. |
| `mtw instance validate` | Validate installation configuration without migrating data. |
| `mtw instance init` | Initialize a new SQLite installation or validate an existing installation. Preserve keys and counter. |
| `mtw database init` | Initialize an empty selected SQLite, MSSQL, or PostgreSQL database. |
| `mtw database migrate [--upgrade] [--vacuum]` | Validate or explicitly apply Alembic revisions. |
| `mtw instance set-admin --login NAME` | Explicitly replace administrator credentials and application keys. Prompt for the password. |
| `mtw instance backup-sqlite [--name NAME.bak]` | Create an integrity-checked SQLite backup. |
| `mtw instance restore-sqlite --database FILE` | Restore SQLite into an unused configured filename. |
| `mtw instance restore --bundle DIRECTORY` | Verify and restore a matching portable SQLite/instance set. Restore RDF separately. |
| `mtw instance update-year --target-year YEAR` | Explicitly update year history and clear derived caches. |
| `mtw rdf clean --target-year YEAR --mesh FILE` | Load English RDF into unused storage and build the index. |
| `mtw rdf restore --backup FILE` | Restore all RDF graphs into unused storage. |
| `mtw rdf ensure` | Keep a matching prepared dataset; otherwise initialize unused RDF storage. |
| `mtw rdf backup [--name NAME.nq.gz]` | Dump all graphs from a stopped triplestore. |
| `mtw rdf rebuild-lookup` | Recreate the translation duplicate lookup for an existing dataset. |
| `mtw rdf update --target-year YEAR --mesh FILE --translations FILE` | Combine new English RDF with retained translations. |
| `mtw rdf update --target-year YEAR --mesh FILE --backup FILE [--deleted FILE]` | Combine prepared English RDF with inactive source records and translations retained from a full backup. |
| `mtw rdf serve [--ui]` | Serve completed RDF storage. Use the anonymous UI only on loopback. |
| `mtw instance set-admin --worker` | Rotate only the worker API key in the existing administrator file. Restart both services. |
| `mtw tools COMMAND` | Run a [standalone RDF tool](../src/tools/README.md) without instance configuration. |
| `mtw app`, `mtw worker` | Start separate existing Flask/Waitress services. |
| `mtw app-health`, `mtw worker-health`, `mtw fuseki-health` | Check existing service endpoints. Fuseki uses `/$/ping`. |
| `mtw backup [--name NAME]` | Create a matching SQLite, RDF, configuration, resource, and key bundle. |

`mtw instance init` reports the private file that contains the initial password.
New 1.8.0 installations also use `INSTANCE/conf/cred/docker-initial-admin-password.txt`,
including native installations. The filename is retained for compatibility.
Existing installations keep their credentials.

`mtw fuseki-health` prints `OK` and returns exit code `0` when Fuseki responds.
It prints `STOPPED` and returns exit code `1` when the configured endpoint refuses
the connection. Other failures, including timeouts and HTTP errors, log an error
and return exit code `1`.

### Progress and logs

RDF commands and standalone tools report operation phases to the console and
`INSTANCE/logs/mtw_cli.log`. They report the start, outcome, and elapsed time.
During a long phase, an activity message appears every 30 seconds.
Downloads also report page counts. Activity messages do not indicate a percentage.
Standalone tools can create the log directory without a prepared instance or INI.

### RDF input formats

| Input | Supported formats |
| --- | --- |
| `clean --mesh`, initial `ensure`, `update --mesh`, configured `MESH_FILE` | N-Triples, Turtle, and N-Quads; plain or gzip-compressed |
| `update --translations` | N-Triples, Turtle, and N-Quads; plain or gzip-compressed |
| `update --backup` | N-Triples, Turtle, and N-Quads (`.nq`, `.nq.gz`) |
| `restore --backup` | N-Triples, Turtle, and N-Quads; plain or gzip-compressed |

Use the extension for the file's actual RDF serialization. Renaming a file does
not convert it. Malformed RDF is rejected before loading.
Use `.nt`, `.ttl`, `.nq`, or the matching `.gz` extension.
All input graphs are merged into the default graph. Graph names are discarded.
The same RDF formats are supported by the RDF-input [standalone tools](../src/tools/README.md).

When `mtw rdf clean`, initial `mtw rdf ensure`, or `mtw rdf update` initialize
storage, they replace versioned URI prefixes `http://id.nlm.nih.gov/mesh/<year>/` with
`http://id.nlm.nih.gov/mesh/` before loading. The input file stays unchanged.
Preparation metadata records the checksum of the original input file.
`mtw rdf ensure` retains an existing matching prepared dataset without reloading it.

`mtw rdf backup` defaults to `<SPARQL_DATASET>_YYYY-MM-DD_HH-MM-SS.nq.gz`,
for example `mesh_2026-12-13_12-48-34.nq.gz`. The timestamp uses UTC.
Use `--name` to select another filename. Existing files are never overwritten.

`mtw backup` includes the full dataset as `fuseki.nq.gz` and default-graph
translation triples as `translation.nt.gz`. The translation file is accepted by
`mtw rdf update --translations`. For its use in MTW 1.8.0, follow
[Annual update](rdf.md#annual-update).

`mtw rdf update --backup FILE` extracts translations from a full Fuseki backup.
It accepts the formats listed above and selects only
`http://www.medvik.cz/schema/mesh/vocab/#` predicates from all input graphs.
Translation extraction excludes old English triples. Graph names are discarded.

`--mesh` also accepts `mesh_complete.ttl.gz`. This prepared file already contains
official MeSH and the inactive records supplied with that release. Do not add a
separate `get-inactive` output when using this file.

With `--backup`, update also retains official backup records marked
`meshv:active false` and their required linked concepts and terms.
Add `--deleted deleted_mh.txt` to recover additional deleted records identified
by the report. The report is optional. It must contain tab-separated `Language`,
`DescriptorUI`, `ConceptUI`, and `String` columns. Only `ENG` rows are used.
`--deleted` requires `--backup`. Bare report filenames resolve under
`MTW_DATA_DIR/imports/rdf/`. Other relative report paths start in `MTW_DATA_DIR`.
Missing or invalid reports and report identifiers absent from the backup fail.
Inactive backup recovery requires unversioned NLM MeSH resource IRIs.

The new source supplies the official values for resources it contains.
Update rejects active/inactive disagreements between the new source and recovered
records. Without a report, update retains known inactive records but does not
identify additional deletions from the difference between the datasets.
Recovery counts and supplied report checksums are recorded in `ready.json`.
Update uses local files. It does not run `get-inactive` or download RDF.

Use exactly one of `--backup` and `--translations`.
Use `--backup` for existing installations that must preserve inactive source data.
With `--translations`, all required inactive source data must be in `--mesh`.
For example, `mtw rdf update --target-year 2027 --mesh mesh2027.ttl.gz --translations translation.ttl.gz`
accepts two Turtle graphs without a separate conversion command.
`mtw rdf restore --backup FILE.nq.gz` restores a full dataset without this splitter.
Restore does not normalize MeSH namespaces. All formats restore triples into
the default graph. N-Quads graph names are not preserved.
Use native backend backup and restore
procedures for MSSQL and PostgreSQL. Portable bundles currently require SQLite.
Do not treat backend selection as data conversion.

### Translation duplicate lookup

`rdf clean`, `rdf restore`, `rdf update`, and initial `rdf ensure` recreate the
translation lookup. Preparation succeeds only after the lookup is complete.
Descriptor and qualifier translations have separate uniqueness checks.
Comparison ignores case and preserves accents. Existing imported duplicates are
retained and their group count is reported.
Each successful rebuild also writes a CSV report and logs its path:
`MTW_DATA_DIR/lookups/<dataset>-duplicates_YYYY-MM-DD_HH-MM-SS_ffffffZ.csv`.
The timestamp uses UTC. Reports use UTF-8 with a byte order mark.
Each report lists the labels and term, concept, and descriptor URIs for all
duplicate groups. The `preferred` field identifies preferred terms within each
concept. If there are no duplicates, the file contains only the header.
Existing report files are retained. Completed `rdf ensure` does not create a report.

Use the [duplicate lookup analysis query](translation-duplicates.sql) to inspect
these groups in `MTW_DATA_DIR/lookups/<SPARQL_DATASET>.sqlite3`. The query lists
each matching label, term, concept, and descriptor. It uses the same stored keys
and distinct-term counting rule as the reported count.
The maintained query is packaged in `shared/templates/sql/translation-duplicates.sql`.

For an existing installation without a lookup or with an older lookup schema,
run `mtw rdf rebuild-lookup`.
Use this command after direct RDF changes or a lookup synchronization warning.
Stop the MTW app, worker, and Fuseki before running it. Use the same instance,
configuration, and RDF storage selection as the installation.
The command accepts the common CLI options and no RDF loading arguments.
It does not reload RDF or change translation labels. It returns `0` on success
and the standard nonzero exit code on failure. An incomplete RDF preparation
still requires the documented preparation recovery operation.

Before using the updated complete Docker Compose installation, run
`mtw instance prepare` with the matching version through its `app-prepare` service.
The lookup is stored under `MTW_DATA_DIR/lookups/`. Do not copy an old lookup
over a current installation. Missing, stale, or unsynchronized lookups block
translation term edits until a successful rebuild.

### Instance restore and administrator options

All CLI SQLite restore operations require the current supported schema revision
in `alembic_version.version_num`. This includes `rdf restore --management-db`.
Missing, empty, older, unknown, and multiple revisions are rejected.
Keep the original backup unchanged. Migrate a separate transfer copy before restore.
Use the [Windows legacy upgrade guide](windows-legacy-upgrade.md) or
[Docker legacy upgrade guide](docker-legacy-upgrade.md) for historical databases.

For explicit instance restore, use `--database FILE --config FILE --admin FILE --counter FILE`.
This operation uses the selected `--config` path as both the source and output INI.
First copy the source INI to `NEW-INSTANCE/conf/restore.ini` and select that copy.
Do not pass the original backup INI. Do not precreate `conf/mtw.ini` in the fresh
destination: restore refuses an instance that already contains that file.
Keep selecting `restore.ini` in subsequent commands. For bundle restore, omit
`--config` to restore the bundled main INI into the new instance's `conf/mtw.ini`.
`--password-file FILE` can supply a private administrator password for `set-admin`
without placing it in the command line. The legacy `--pwd` option remains available.
Prefer the prompt or a protected password file. Command-line values can appear in
process listings and shell history.

### RDF input filenames

For `mtw rdf` commands, a filename without a directory in `--mesh`,
`--translations`, or `--backup` selects a file in
`MTW_DATA_DIR/imports/rdf`, which defaults to `INSTANCE/_data/imports/rdf`.
The CLI does not search the current directory.
Supply each filename explicitly. The CLI does not select files automatically.

Relative paths with a directory, such as `imports/rdf/mesh2027.nt.gz`, start in
`MTW_DATA_DIR`. Absolute paths remain supported. To select a file in the
current directory, use its absolute path. `MESH_FILE` in the INI remains relative
to the selected INI directory. `--management-db` keeps its existing path rules.

For example, put both files in `instance/_data/imports/rdf`, then run:

```text
mtw rdf update --target-year 2027 --mesh mesh2027.nt.gz --backup mesh-full.nq.gz
```

## RDF preparation retry

`mtw rdf clean`, `mtw rdf restore`, and `mtw rdf update` accept `--retry`.
Correct the input or configuration error first. Stop Fuseki and all writers.
Repeat the failed command with `--retry` and the same storage settings.
Keep the required input options. The command restarts the full preparation.
It does not continue from the last completed load or index step.

`--retry` requires a `preparing` marker and no `ready.json` in the triplestore.
It refuses completed and unmarked datasets. It does not reset existing datasets.
The command retains failed triplestore and text index files in unique sibling
directories named `<storage-directory>.failed-<suffix>`. Logs show their paths.
Keep these directories until preparation and validation succeed.
Allow enough free space for both the retained files and the new dataset.
Retry does not replace a management database restored before a failure.
Select an unused `--management-name` if that database already exists.

For Docker commands, follow the [retry procedure](docker.md#retry-a-failed-rdf-preparation).

## Native workflow

Follow [Windows deployment](windows.md) for installation and service setup.
Follow [native RDF tasks](rdf.md) for source preparation, loading, serving,
restoring, and annual updates. Follow [maintenance and recovery](operations.md)
for complete installation backups and recovery.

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
configuration, private settings, administrator keys, and `pid_counter.json` if present.
Create `conf/cred/mtw.secrets.ini` from the new `conf/cred/mtw.secrets.example.ini` template.
Move applicable private settings from the legacy configuration into the new file.
Migrate a separate transfer copy before CLI restore. Do not initialize a replacement database.
Set the historical `TIMEZONE`, validate the copy with `mtw database migrate`, then apply
`mtw database migrate --upgrade`. Restore the migrated copy into an unused destination.
Run `mtw instance init` to validate the restored installation. Use [the native Windows upgrade guide](windows-legacy-upgrade.md)
or [the legacy Docker upgrade guide](docker-legacy-upgrade.md) for the applicable deployment.

Follow [UTC database migration](database.md#utc-database-migration) for historical data.
For server databases, verify a backend-native backup before upgrading.
Use `--vacuum` only with SQLite and `--upgrade`.
If compaction fails, the migration remains applied. Restore matching backups for rollback.

Current CLI limitation: `mtw instance init` requires a counter for an existing
database. `mtw instance restore` also requires a counter. These checks can block
an upgrade from an original installation where the optional file was never created.
Do not reset administrator keys unless the upgrade procedure explicitly requires it.

Stop the MTW app, worker, legacy launchers, and external writers before offline commands.
All backup commands refuse to run while the CLI app or worker is running.
The CLI app and worker cannot start until the backup finishes.
Stop Fuseki before `mtw backup` or `mtw rdf backup`.
`mtw backup` and RDF `backup`, `clean`, `restore`, `update`, and initial `ensure`
check the same `/$/ping` endpoint as `mtw fuseki-health` before taking storage locks.
They return exit code `1` if Fuseki responds or the check is inconclusive.
Only a refused connection allows the operation to continue.
Set `FUSEKI_BIND` and `FUSEKI_PORT` to the actual service endpoint.
A completed `rdf ensure` only validates metadata and does not require stopped Fuseki.
This check does not replace storage locks or the requirement to stop all writers.
Use local storage. Do not use network filesystems or delete persistent OS lock files.
If `_lockdb.lock` remains after abrupt termination, confirm that no operation or writer
is running before removing that maintenance flag. Never remove an active lock.

Failed RDF preparations remain incomplete. Use [RDF preparation retry](#rdf-preparation-retry)
or select fresh storage.
Restore and backup refuse existing destinations. Protect backups because they include
private configuration and keys. On Windows, restrict instance and backup ACLs to
the service account and administrators; POSIX permission bits do not configure ACLs.
Keep previous storage for rollback.

Exit codes are `0` for success, `1` for an operation failure, `2` for invalid syntax,
and `130` for interruption outside the active server loop.
A normal console or SIGTERM stop during serving returns `0`. Logs use standard output/error and do not print passwords.
