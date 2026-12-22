# MTW management CLI reference

Replace `<YEAR>` with the selected MeSH year before running commands.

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

For `mtw tools`, use [RDF tool configuration and paths](#rdf-tool-commands).

| File in `INSTANCE/conf/` | Role | Operator action |
| --- | --- | --- |
| `mtw-dist.ini` | Public installation template supplied with the Windows package | Keep the supplied file unchanged. |
| `mtw.ini` | Active instance configuration for the MTW app, worker, and management commands | Review and edit this file for the deployment. |

Run `mtw instance prepare --instance-dir PATH` before configuring a new instance.
Preparation creates a missing `conf/mtw.ini` from the supplied defaults.
It preserves an existing `conf/mtw.ini`. After an upgrade, review new template
settings and apply the required changes to the active configuration.

### Required instance resources

These requirements apply to Windows, Linux, and Docker installations.
Check that `INSTANCE/conf/mesh_tree_top_<language>.json` exists for the configured
`TARGET_LANG`. Keep the supplied `mesh_tree_top_*.json` files and
`INSTANCE/conf/norm_chars_table.tsv.txt` in the instance configuration directory.

### Configuration paths and overrides

Use `--instance-dir PATH` or `MTW_INSTANCE_DIR`. The default is `instance` in the
current directory. Use an absolute path for scheduled tasks and production services.
Use `--config PATH` or `MTW_CONFIG` to select the main INI. The default is
`INSTANCE/conf/mtw.ini`.
The packaged `mtw-server.exe` and `mtw-worker.exe` use the same default and
configuration environment variables. Edit `mtw.ini` to configure the active instance.
If the selected INI is missing, app and worker startup fails with a preparation
instruction. Use `--config` to select an alternative INI explicitly.
Explicit CLI paths are relative to the current directory, except for RDF input
filenames without a directory (see [RDF input filenames](#rdf-input-filenames)). Paths from INI settings
are relative to the selected INI directory. Common options can follow a subcommand.
Compatibility executables retain instance-relative paths for explicit `--config`
arguments, such as `--config conf/mtw.ini`.

Resolve values in this order: CLI argument, environment variable, INI value, default.
Use `--set SECTION.OPTION=VALUE` to override a public INI setting for one command.
For example, `--set sparqlconf.SPARQL_HOST=http://127.0.0.1:3030/` selects a local endpoint.
Keep private settings in `INSTANCE/conf/cred/mtw.secrets.ini`.
For native commands, use the INI or environment variables instead of `.env`.

| CLI option | Environment | INI `[management]` | Default |
| --- | --- | --- | --- |
| `--backup-dir` | `MTW_BACKUP_DIR` | `BACKUP_DIR` | `INSTANCE/_data/backups` |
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
Set environment overrides directly, for example `MTW_JAVA=C:/Programs/Java/bin/java.exe`.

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
except for [RDF input filenames](#rdf-input-filenames) without a directory.
All `mtw rdf` commands and `mtw backup` validate the selected assembler against
`SPARQL_DATASET` and use the matching storage paths.
For example, `mtw --assembler instance/conf/mesh-custom.ttl rdf serve` selects a
custom assembler. Select one explicit file path for each operation.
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
The CLI refuses nonempty storage and does not remove existing data automatically.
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

Use `--host`, `--port`, and app `--prefix` for serving and health commands.
Their defaults are loopback, the existing service ports, and app prefix `mtw`.
Environment/INI names are `MTW_APP_BIND`/`APP_BIND`, `MTW_WORKER_BIND`/`WORKER_BIND`,
`MTW_APP_PORT`/`APP_PORT`, `MTW_WORKER_PORT`/`WORKER_PORT`, and `MTW_APP_PREFIX`/`APP_PREFIX`.
Fuseki uses `MTW_FUSEKI_PORT`/`FUSEKI_PORT`.

Default ports are `5900` for the app, `5903` for the worker, and `3030` for Fuseki.
The app's default prefix is `/mtw/`. App and worker commands accept `--threads`
(default `4`), `--debug`, and `--relax`. App also accepts `--fqdn`.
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
Keep the worker's `--relax` option disabled in private mode.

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
| `mtw instance update-year --target-year YEAR` | Explicitly update year history and clear derived caches. |
| `mtw rdf clean --target-year YEAR --mesh FILE` | Load English RDF into unused storage and build the index. |
| `mtw rdf restore --backup FILE` | Restore all RDF graphs into unused storage. |
| `mtw rdf ensure` | Keep a matching prepared dataset; otherwise initialize unused RDF storage. |
| `mtw rdf backup [--name NAME.nq.gz]` | Dump all graphs from a stopped triplestore. |
| `mtw rdf update --target-year YEAR --mesh FILE --translations FILE [--inactive FILE]` | Combine new English RDF, retained translations, and an optional prepared inactive supplement. |
| `mtw rdf serve [--ui]` | Serve completed RDF storage. Use the anonymous UI only on loopback. |
| `mtw app`, `mtw worker` | Start separate existing Flask/Waitress services. |
| `mtw app-health`, `mtw worker-health`, `mtw fuseki-health` | Check existing service endpoints. Fuseki uses `/$/ping`. |
| `mtw backup [--name NAME]` | Create a matching SQLite, RDF, configuration, resource, and key bundle. |

`mtw instance init` reports the private file that contains the initial password.
New 1.8.0 installations also use `INSTANCE/conf/cred/docker-initial-admin-password.txt`,
including native installations. The filename is retained for compatibility.
Existing installations keep their credentials.

### RDF input formats

| Input | Supported formats |
| --- | --- |
| `clean --mesh`, initial `ensure`, `update --mesh`, configured `MESH_FILE` | N-Triples (`.nt`, `.nt.gz`) and Turtle (`.ttl`, `.ttl.gz`) |
| `update --translations` | N-Triples (`.nt`, `.nt.gz`) and Turtle (`.ttl`, `.ttl.gz`) |
| `update --inactive` | N-Triples, Turtle, and N-Quads, plain or gzip-compressed |
| `update --backup` | N-Triples, Turtle, and N-Quads (`.nq`, `.nq.gz`) |
| `restore --backup` | Jena RDF input formats, including plain or gzip-compressed N-Triples, Turtle, and N-Quads |

Use the extension for the file's actual RDF serialization. For example, name
gzip-compressed Turtle input `mesh.ttl.gz`. Malformed RDF is rejected before loading.

When `mtw rdf clean`, initial `mtw rdf ensure`, or `mtw rdf update` initialize
storage, they replace versioned URI prefixes `http://id.nlm.nih.gov/mesh/<year>/` with
`http://id.nlm.nih.gov/mesh/` before loading. The input file stays unchanged.
Preparation metadata records the checksum of the original input file.
`mtw rdf ensure` retains an existing matching prepared dataset without reloading it.

`mtw rdf backup` defaults to `<SPARQL_DATASET>_YYYY-MM-DD_HH-MM-SS.nq.gz`.
The timestamp uses UTC.
Use `--name` to select an unused filename, such as `--name before-update.nq.gz`.
The command preserves existing files.

`mtw backup` includes the full dataset as `fuseki.nq.gz` and default-graph
translation triples as `translation.nt.gz`. The translation file is accepted by
`mtw rdf update --translations`. For its use in MTW 1.8.0, follow
[Annual update](rdf.md#annual-update).

`mtw rdf update --backup FILE` extracts translations from a full Fuseki backup.
It accepts the formats listed above and selects only
`http://www.medvik.cz/schema/mesh/vocab/#` predicates. For N-Quads, it selects
triples from all input graphs and discards graph names. Previous English records
are recovered separately for inactive records and their required links.
Use exactly one of `--backup` and `--translations`.
With `update --translations`, optional `--inactive FILE` loads one prepared
English inactive supplement with `--mesh`. It uses the same MeSH namespace
normalization as `--mesh`. Use this option only with `rdf update --translations`.
Supply a nonempty, valid RDF file. Missing, empty, or
malformed inactive input fails preparation before loading. Failures return
exit code 1; unsupported command options return exit code 2.
Identify deletions and resolve conflicting labels and links during supplement review.
Use the [inactive-record preparation workflow](rdf.md#3-prepare-optional-inactive-records)
to prepare and review the supplement before importing it.
For example, `mtw rdf update --target-year "<YEAR>" --mesh mesh.ttl.gz --translations translation.ttl.gz`
accepts two Turtle graphs without a separate conversion command.
`mtw rdf restore --backup FILE.nq.gz` restores a full dataset without this splitter.
Restore does not normalize MeSH namespaces. Turtle and N-Triples restore triples
into the default graph. Use N-Quads backups to preserve named graphs.
Use native backend backup and restore
procedures for MSSQL and PostgreSQL. Portable bundles currently require SQLite.
Keep the same database backend when restoring data.

### Select an RDF update route

Use this table for MTW 1.8.0 annual updates and legacy imports into a prepared
English dataset. Both routes require the English source for the selected year.

| Available input and required result | Route |
| --- | --- |
| Full previous dataset backup; recover its translations and historical inactive records with their required links | `rdf update --backup FILE` |
| Reviewed translation file; the prepared English input already includes the required inactive records | `rdf update --translations FILE` |
| Reviewed translation file and a separate reviewed English inactive supplement | `rdf update --translations FILE --inactive FILE` |

Use `mtw tools nt2trx` when translations from a full backup need separate review
or modification before import. Pass the accepted output to `--translations`.
This extraction supplies translation predicates. Supply the required English
inactive records through `--mesh` or `--inactive` for this route.
For preparation and review, follow [RDF preparation](rdf.md#3-prepare-optional-inactive-records).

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
Keep the original backup INI unchanged. Start with a fresh destination that
contains only the copied `conf/restore.ini` configuration file.
Keep selecting `restore.ini` in subsequent commands. For bundle restore, omit
`--config` to restore the bundled main INI into the new instance's `conf/mtw.ini`.
For `mtw instance set-admin --login NAME`, select one password method:

| Method | Example |
| --- | --- |
| Interactive password prompt | `mtw instance set-admin --login admin` |
| Private password file | `mtw instance set-admin --login admin --password-file administrator-password.txt` |
| Legacy command-line password | `mtw instance set-admin --login admin --pwd "<PASSWORD>"` |

`--pwd` and `--password-file` are mutually exclusive. Command-line passwords can
appear in shell history and process arguments. Use the prompt or a private
password file to keep the password out of command-line arguments.

### RDF input filenames

For `mtw rdf` commands, a filename without a directory in `--mesh`,
`--translations`, `--inactive`, or `--backup` selects a file in the selected instance's
`_data/imports/rdf` directory. Supply each filename explicitly.

Relative paths with a directory, such as `imports/mesh.nt.gz`, start in
`MTW_DATA_DIR` (default: `INSTANCE/_data`). Absolute paths remain supported. To select a file in the
current directory, use its absolute path. `MESH_FILE` in the INI remains relative
to the selected INI directory. `--management-db` keeps its existing path rules.

For example, put both files in `instance/_data/imports/rdf`, then run:

```text
mtw rdf update --target-year "<YEAR>" --mesh mesh.nt.gz --backup mesh-full.nq.gz
```

## RDF tool commands

Use `mtw tools` from the installed Python package or `mtw.exe tools` on Windows.
Run `mtw tools --help` to list commands and `mtw tools COMMAND --help` for options.
These commands run independently of the database, worker, and Fuseki.
They use CLI arguments and environment variables instead of the instance INI or `.env`.
A new inactive download requires NLM access.

The RDF-input tools `update-ns`, `nt2trx`, and `extract-deleted` require Java and
the full Apache Jena distribution. Set `JENA_HOME`, or use `--jena-home PATH`.
Select Java with `--java`, `MTW_JAVA`, `JAVA_HOME`, or `java` on `PATH`, in that order.
Use `--java-options` for JVM options. These tools do not read Java settings from the INI.
Docker includes Java and Jena. `trx2nt` and `get-inactive` do not require them.

Use `MTW_INSTANCE_DIR` or `--instance-dir PATH` to select the instance directory.
The default is `./instance`. Use `MTW_DATA_DIR` to select a separate data directory.
If it is unset or empty, tools use `MTW_INSTANCE_DIR/_data`.
Bare input filenames and output prefixes select `MTW_DATA_DIR/imports/rdf/`.
Default outputs also use this directory. Relative paths with a directory start
in `MTW_DATA_DIR`. For example, `backups/previous/mesh_bkp.nt.gz` selects
`MTW_DATA_DIR/backups/previous/mesh_bkp.nt.gz`.
Use an absolute path to select a file in the current directory.

Tools report progress to the console and `MTW_INSTANCE_DIR/logs/mtw_cli.log`.
They create the log directory when needed. Long phases report activity every
30 seconds. Interactive progress bars clear and redraw around console log messages.
Redirected output contains phase and activity logs without animated bars.

Use [native RDF tasks](rdf.md) for complete preparation procedures and validation.
For dataset selection and editorial decisions, use the
[wiki](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
Work on copies in a staging directory. Retain the original inputs.
Use new output names or directories for each run. Some tools overwrite output files.
Validate generated RDF with Jena `riot --validate` before loading it.
Check output existence, nonempty content, expected records, and data coverage.

### Tool arguments and outputs

RDF inputs accept `.nt`, `.ttl`, `.nq`, and their `.gz` variants.
Use the extension for the actual serialization. All graphs are merged into one
graph. Graph names are discarded. The original input files are retained.
Malformed RDF fails before a transformed output is published.

| Tool | Purpose and input | Arguments | Output and limits |
| --- | --- | --- | --- |
| `mtw tools update-ns` | Replace an IRI prefix in RDF. | `inputFile ns_old ns_new outputFile` | Writes gzip N-Triples to the explicit output path. Use `.nt.gz`. Changes resource and datatype IRIs. Preserves literal text. Review identifier changes separately. |
| `mtw tools get-inactive` | Fetch inactive records from the fixed NLM SPARQL endpoint. | No CLI arguments. Confirm the interactive prompt for a new download. | Writes `mesh_inactive.ttl` in `MTW_DATA_DIR/imports/rdf/`. An existing file is reused without validation. Move it to a separate location to download again. New downloads require resource and triple counts. Each resource must have 1 to 9,000 triples. The tool validates each resource's triple count and the initial and final totals. Unavailable counts, mismatches, or unsupported resource sizes return exit code 1. New downloads use a temporary file until validation succeeds. Failures and interruptions remove the temporary file. |
| `mtw tools extract-deleted` | Recover official inactive records from an RDF backup. An optional `deleted_mh.txt` adds newly deleted records. | `meshrdf [deleted] [--current-source FILE] [--out FILE]` | Writes plain N-Triples; default `mesh_inactive_backup.nt` in `MTW_DATA_DIR/imports/rdf/`. Always selects backup subjects with boolean `meshv:active false`. Follows descriptor-to-concept and concept-to-term links. Excludes MTW translation predicates. Uses unversioned NLM MeSH resource IRIs. Optional `--current-source FILE` accepts the supported RDF formats and excludes all backup triples for subjects present in that source. An explicitly active current subject that the backup or report identifies as inactive fails. The output must differ from the current source. Without this option, historical linked subjects can conflict with the current source when merged. An optional report requires tab-separated `Language`, `DescriptorUI`, `ConceptUI`, and `String` columns; selects `ENG` rows. Missing report identifiers or linked resources fail. Writes one false active marker per selected inactive or reported subject. Prefixes matching report labels with `[OBSOLETE] ` only once. Processes RDF without retaining the complete graph in memory. Replaces the destination only after success. Failures remove temporary files and return exit code 1. |
| `mtw tools trx2nt` | Convert extended UMLS translation TSV, plain or gzipped, into translation RDF. | `inputFile langCode meshxPrefix [--out PREFIX]` | Writes `PREFIX-LANGUAGE_YYYY-MM-DD.nt.gz`; default prefix `mesh-trx`. Requires the 11 columns below in order. Match `langCode` and `meshxPrefix` to `TARGET_LANG` and `TARGET_NS`. Generates new UUIDs for translated resources. Use a full RDF backup to preserve existing resource identifiers for recovery. |
| `mtw tools nt2trx` | Extract MTW translation predicates from RDF. | `inputFile [--out PREFIX]` | Writes `PREFIX_YYYY-MM-DD.nt.gz`; default prefix `mtw-trx`. Selects the fixed `http://www.medvik.cz/schema/mesh/vocab/#` predicate namespace from all input graphs. Omits unrelated predicates and graph names. Use for separate translation review before `rdf update --translations`; see [Select an RDF update route](#select-an-rdf-update-route). |

`YYYY-MM-DD` in generated filenames is the run date, not the MeSH data year.
Use the shared [exit codes](#exit-codes).
The extractor can produce an empty file when no inactive records are found.
Load the supplement only when it contains records.
The old default filename was `mesh_inactive_new.nt`; use `--out mesh_inactive_new.nt`
if an existing procedure requires that filename.
The inactive downloader has no year selector. Review its live endpoint output
against the selected data year and source namespace.
Follow the [inactive-record preparation paths](rdf.md#3-prepare-optional-inactive-records)
for release-dependent commands, current-source checks, and merging.

### Current source

`extract-deleted --current-source FILE` is optional. Use it when the matching
new-year English RDF is available and the recovered supplement will be combined
with that RDF. Supply the authoritative English source for that release.
The option does not download a source, detect deletions, or select a year.

Before the new RDF release is available, use the MTW full backup and
`deleted_mh.txt` alone. After publication, select the matching new-year English
RDF as the current source. Newly deleted records can still be active in the
previous-year backup.

When a current source is supplied, all historical outgoing triples for subjects
present in that source are omitted. Links from retained obsolete records to
those subjects remain. For example, an obsolete record can still link to a
concept whose label and preferred term come from the current source.
An explicitly active current subject that the backup or report identifies as
inactive causes extraction to fail. Check the source year and report before retrying.

If the current source already includes a reviewed fresh NLM inactive supplement,
use that combined file to filter additional backup recovery. This gives both
current inputs precedence over the historical backup. Use the filtered supplement
from this extraction for the merge. See the
[preparation guide](rdf.md#3-prepare-optional-inactive-records).

### Extended UMLS TSV input

Use a `.txt` or `.txt.gz` input filename. The converter rejects other plain-text
extensions. Check that the generated output contains the expected records.

`mtw tools trx2nt` requires these columns in order:

```text
DescriptorUI  ConceptUI  Language  TermType  String  TermUI  ScopeNote  Tree  Created  Relation  ParentCUI
```

Use tabs as separators. A header starting with `DescriptorUI` is optional.
Keep empty columns. The implementation uses the supplied `langCode` for output
language tags and does not use `Language`, `TermUI`, or `Tree` to create triples.
Source resource IRIs use the fixed unversioned NLM MeSH namespace. Review any
mapping needed for a versioned English source before loading converted output.
Supply `Relation` and `ParentCUI` for custom concept `PEP` rows.
Review main headings (`MH`), preferred terms (`PEP`), and entry terms (`ET`) in
the resulting RDF. Complete editorial review before loading the converted data.

### Tool examples

Run the tools needed for the chosen workflow. Paths are examples:

```text
mtw tools update-ns mesh.nt.gz "http://id.nlm.nih.gov/mesh/<YEAR>/" http://id.nlm.nih.gov/mesh/ mesh-unversioned.nt.gz
mtw tools get-inactive
mtw tools extract-deleted old-mesh.nq.gz
mtw tools extract-deleted old-mesh.nq.gz deleted_mh.txt --out mesh_inactive_early.nt
mtw tools extract-deleted old-mesh.nq.gz deleted_mh.txt --current-source mesh.nt.gz --out mesh_inactive_backup.nt
mtw tools trx2nt trans_only_extended.txt fr http://id.mesh.fr/ --out translation
mtw tools nt2trx old-mesh.nq.gz --out mtw-trx
```

The first example changes source identifiers. Use it only when the reviewed
workflow requires an unversioned source namespace. Keep a versioned source and
select the matching `SOURCE_NS` when that is the intended dataset model.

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
For offline storage operations, stop the services and use
`docker compose -f compose.install.yaml run --rm --no-deps mtw COMMAND` as shown above.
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
Migrate a separate transfer copy before CLI restore. Use the restored database afterward.
Set the historical `TIMEZONE`, validate the copy with `mtw database migrate`, then apply
`mtw database migrate --upgrade`. Restore the migrated copy into an unused destination.
Run `mtw instance init` to validate the restored installation. Use [the native Windows upgrade guide](windows-legacy-upgrade.md)
or [the legacy Docker upgrade guide](docker-legacy-upgrade.md) for the applicable deployment.

Follow [UTC database migration](database.md#utc-database-migration) for historical data.
For server databases, verify a backend-native backup before upgrading.
Use `--vacuum` only with SQLite and `--upgrade`.
If compaction fails, the migration remains applied. Restore matching backups for rollback.

`mtw instance init` copies `resources/mtw/pid_counter.json` to
`conf/pid_counter.json` for a new database when the counter is missing.
For an existing database, preserve its matching counter when available.
Identifiers use `PID_PREFIX_CONCEPT` + `TARGET_YEAR` + a number padded to at least
four digits. For example, prefix `F` and target year `2027` start at `F20270001`.
If the counter is missing and the RDF dataset has no identifiers beginning with
the configured prefix and target year, use `mtw instance init --empty-counter`.
Earlier-year identifiers alone do not require the original counter.
This option preserves an existing counter. The operator must check RDF first;
the command does not perform this check. Allocation rejects an identifier already
in RDF and a concept that already has an identifier. A collision stops allocation;
it does not advance the counter to find an unused number.
`mtw instance restore` requires a counter file. When the empty-counter condition
is met, use a separate copy of the empty template as its
`--counter FILE` input. See the [transfer checklist](legacy-data-migration.md#missing-concept-counter).
Preserve administrator keys through the upgrade. Replace them only when the
selected upgrade procedure requires it.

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
Use local storage. Keep persistent OS lock files in place.
If `_lockdb.lock` remains after abrupt termination, confirm that no operation or writer
is running before removing that stale maintenance flag. Keep active locks in place
until the operation finishes.

Failed RDF preparations remain incomplete. Select fresh storage before retrying.
Restore and backup refuse existing destinations. Protect backups because they include
private configuration and keys. On Windows, restrict instance and backup ACLs to
the service account and administrators; POSIX permission bits do not configure ACLs.
Keep previous storage for rollback.

## Exit codes

Exit codes are `0` for success, `1` for an operation failure, `2` for invalid syntax,
and `130` for interruption. Logs use standard output/error and do not print passwords.
