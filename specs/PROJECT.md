# MTW-MeSH project constraints

This specification defines development and operations constraints.
Follow [AGENTS.md](../AGENTS.md) for change policy and quality checks.
Use [README.md](../README.md) for developer setup and links to operator guides.

## Storage terminology

Use `database` only for relational storage: SQLite, PostgreSQL, or MSSQL.
Use `triplestore` for persistent RDF storage and `dataset` for an RDF dataset.
Use `text index` for the Lucene index associated with a triplestore.
Preserve literal identifiers, commands, and paths, such as `tdb2:location`,
`text:directory`, and `databases/mesh`.

## Purpose and translation languages

MTW-MeSH supports translation of English MeSH into a configured target language.
Use the two-letter `TARGET_LANG` code and the language-name mapping in
`src/shared/templates/target_language.html` for `prompt_trx.html`.
Use `SOURCE_NS` for source MeSH resources and `TARGET_NS` for target resources.
Keep translation processing, validation, views, and exports independent of a
specific target language. Use the configured target language for RDF language tags.
Keep the user interface language separate from the MeSH target language.
Treat Czech configuration values and legacy identifiers as compatibility cases,
not as requirements for other translations.

## Runtime and source layout

For native development, run the MTW app and worker on the Windows host.
Use the existing Flask application factories and Waitress production servers.

- `src/application/` contains the MTW app factory, routes, login, database access,
  audit handling, and presentation code.
- `src/worker/` contains the worker factory, API endpoints, statistics processing,
  export processing, and worker version.
- `src/shared/` contains configuration loading, common file and text helpers,
  API authentication, logging setup, and SPARQL query execution.

The worker and shared Python modules must not import `application`.
Shared Python modules must not import `worker`.
The MTW app must not import worker processing code.
Keep functions used only by the MTW app in `application`.
Keep worker-only processing in `worker/services.py`.

## Docker

### Development RDF service

Use `compose.yaml` to run Fuseki in Linux containers on Docker Desktop or Linux
Docker Engine. Build the `mtw-mesh` image with matching Jena and Fuseki versions.
Keep the relational management database separate from Fuseki.
Keep development SQLite in the host `instance/db` directory.
Bind the published development endpoint to the host loopback address.
Enable the Fuseki administration UI with a separate runtime directory.
Allow anonymous UI access only in this local development mode.

### Complete installation

Use `compose.install.yaml` for the complete local Docker installation.
Build one versioned image for application, worker, Fuseki, and management services.
Define the shared image build only on the `app` service. Other services reuse its
image tag. The complete installation smoke test removes its unique image tag after
removing its containers. Retain the shared build cache.
Use a remote Git tag or full commit. Default an absent or empty `MTW_VERSION` to
`1.8.0`. Allow an explicit local source context for unpublished changes.
Use separate MTW app, worker, and Fuseki services.
Use SQLite in a named volume.
Do not add a separate SQL server service. Use configurable numeric runtime user
and group IDs. Use host bind mounts for instance files, read-only RDF inputs,
and portable backups. Overlay the live SQLite volume at `instance/db`.
Keep exports and temporary locks shared between the MTW app and worker containers.

Use one optional `.env` and root `.env.example` for both Compose installations.
Keep only Docker build, storage, ports, and runtime identity settings in `.env`.
Require explicit instance preparation before a new complete installation.
Always use the host `instance/conf/mtw.ini` in the complete installation.
Read RDF preparation year and source namespace from this INI.
Use its optional `[rdf] MESH_FILE` value for the local RDF input file.
Accept `[docker]` aliases for existing installations. Reject conflicting values.
Validate configuration before loading RDF. Reject mismatched prepared RDF metadata.
Supply Docker overrides through the shared CLI configuration resolver.
Keep CSRF protection enabled. Mount the private configuration file.
Keep the default Fuseki server without the administration UI.

### Storage and startup

Use host `instance/_data/imports/db` and `instance/_data/imports/rdf` for inputs.
Mount their parent at `/input` read-only in container tools.
Write standalone SQLite `.bak` files to `instance/_data/backups/db`.
Write full RDF dumps to `instance/_data/backups/rdf`.
Write matching portable backup sets to `instance/_data/backups/sets`.
Use these defaults in both Compose installations. Create the directories during preparation.
Mount the backup parent at `/backups`. Refuse existing backup destinations.

Run initialization as Compose dependencies before application startup.
Apply the shared instance and database initialization rules below.
Retain configuration, administrator credentials,
session keys, worker keys, and the custom concept counter on restart.
Create an empty custom concept counter only for a new database when no counter exists.
Generate a private initial administrator password file. Do not print its value.
Wait for dependency readiness before starting application services.
Use loopback HTTP with MTW app `--relax` only for local evaluation.
Refuse replacement database initialization when an existing instance loses its SQLite file.

### Backup and RDF preparation

Take a portable backup with writers and Fuseki stopped. Include an integrity-checked
SQLite copy, a full RDF dump, extracted default-graph translation triples, configuration,
resources, administrator keys, the counter, version metadata, and checksums.
Exclude sessions, caches, stale locks, and generated exports.
Publish completed backups into the host backup directory without overwriting existing sets.
Restore into unused storage. Verify checksums before restoring data.
Apply the SQLite restore validation rules below.
Use native backend procedures for MSSQL and PostgreSQL restores.
Keep matching snapshots for rollback.
Invalidate derived application caches when the RDF generation changes.
Apply annual configuration changes only through an explicit operation.

Use the shared RDF preparation and storage rules below.
For Docker preparation, select a fresh named volume and retain the previous volume
for rollback.

## Processing boundary

The MTW app requests statistics and exports through the worker HTTP API.
The worker runs each operation in its request thread. There is no job queue.

Preserve the existing API paths, HTTP methods, authentication, and response bodies.
Preserve the entry script names, CLI options, default ports, and version values.

## Relational database

Use Flask-SQLAlchemy and SQLAlchemy models for MTW app database access.
Keep the extension in `application/modules/extensions.py`.
Keep `User` and `Audit` in `application/modules/models.py`.
Keep the existing database service functions in `application/modules/database.py`.
Return plain dictionaries and lists to callers.
The worker does not initialize a relational database engine.

Select `sqlite` (default), `mssql`, or `postgres` with `[appconf] DATABASE_TYPE`.
Load credentials for the selected database backend only in the MTW app process or
database administration tools. From the private INI file, the worker loads only
the optional worker basic-authentication credentials.

### SQLite

For SQLite, use `SQLITE_DB` (default `mtw`) in `instance/db/`.
Accept `DATABASE_NAME` as a compatibility fallback.
Reject conflicting explicit SQLite names.

### MSSQL

For MSSQL, use the independent `[appconf] MSSQL_DB` name in each main INI file.
Use `mssql+pyodbc` and the configured ODBC driver, host, port,
`MSSQL_ENCRYPT`, and `MSSQL_LONGASMAX` settings.
Choose the SQL Server database collation before initialization.
Its rules govern username uniqueness, string comparison, and report grouping.

Keep `MSSQL_*` connection settings except `MSSQL_DB` in the private `[mssql]` section.
Use `MSSQL_USR` and `MSSQL_PWD` for MSSQL authentication.
Load `MSSQL_DB` only from the main INI file. Its default is `mtw`.
All main configurations share SQL Server connection settings except the database name.
When MSSQL is selected, require both authentication values.

### PostgreSQL

For PostgreSQL, use `[appconf] POSTGRES_DB` (default `mtw`) in each main INI.
Use the synchronous `postgresql+psycopg` dialect with Psycopg 3.
Install `psycopg[binary]` for Windows runtime and packaging support.
Keep `POSTGRES_HOST`, `POSTGRES_PORT` (default `5432`), `POSTGRES_SSLMODE`
(default `prefer`), `POSTGRES_USR`, and `POSTGRES_PWD` in the private `[postgres]`
section. Require both authentication values when PostgreSQL is selected.
Ignore private `POSTGRES_DB` values.
Use the default PostgreSQL schema selected by the connection search path.
Use ordinary case-sensitive username comparison and a nullable unique index.
Choose the database locale before initialization. Do not add `citext` or extensions.

### Schema, timestamps, and reports

Normal MTW app startup validates required tables and columns without applying DDL.
Require the existing SQLite file. Do not silently create an empty replacement.
Keep existing data, indexes, views, and unrelated triggers unchanged.
Use timezone-aware UTC datetime values for `User.created`, `User.updated`,
`Audit.created`, and `Audit.updated`. Require non-NULL timestamp values.
Use a SQLAlchemy UTC datetime type. Reject naive datetime inputs.
Normalize aware inputs to UTC. Store UTC without an offset in SQLite and restore
the UTC timezone when reading. Use `DATETIMEOFFSET` in MSSQL.
Use `TIMESTAMP WITH TIME ZONE` and `statement_timestamp()` insert defaults in PostgreSQL.
Use UTC database defaults. Replace SQLite local-time update triggers with UTC
triggers that preserve explicit timestamp updates.
Display database timestamps with a UTC label. Group reports by UTC calendar month,
independent of the database session timezone.
Keep `targetyear` independent of the timestamp calendar year.

Keep audit snapshots and other large text values as text.
Use `NVARCHAR(max)` for large MSSQL text values.
Do not add foreign keys or cascading deletes to historical audit records.
Build report aggregates from the models instead of depending on database views.
Group resolved reports by `resolvedby`, event, state, month, and target year.
Preserve missing-user groups and historical audit records.

### Historical UTC migration

Use Alembic for the explicit historical local-time to UTC migration.
Never migrate during startup or instance or RDF preparation.
Read the historical source timezone from `[appconf] TIMEZONE` in each main INI.
Use an IANA name such as `Europe/Prague`. If absent or empty, use the local machine
timezone. On Windows, use `dateutil.tz.tzwinlocal()` and the local registry rules.
Use an explicit IANA timezone when historical rules differ from the local rules.
This setting does not change UTC storage or display.
Reject invalid names, NULL or malformed historical timestamps,
ambiguous local times, and nonexistent local times before changing the database.
Use Alembic through the shared management CLI. Validation is the default;
require `--upgrade` to apply revisions. Discover the supported Alembic head.
Future revisions must include their own validation and backend constraints.
Stop writers and verify a database backup before applying the migration.
For SQLite, the migration creates a unique `.pre-utc-*.bak` file beside the
database after preflight and before any changes. In Docker, use
`MTW_SQLITE_BACKUP_DIR=/backups/db` to write it directly to the host backup directory.
Use the SQLite backup API while holding the write lock.
Check the backup with `PRAGMA integrity_check`.
If backup creation or validation fails, stop without applying the migration.
Keep the backup if migration fails. Do not create backups during validation-only
runs or when the database already has the UTC revision.
Do not create automatic backups for other database backends.
Support optional SQLite compaction with `--upgrade --vacuum`. Run `VACUUM` after
the migration commits, outside a transaction. Allow this operation on databases
already at the UTC revision. Reject `--vacuum` without `--upgrade` and for other
backends. If compaction fails, report that the migration remains committed.
Preserve all other row values, including password hashes and audit snapshots.
Record the current Alembic revision in `alembic_version`. Reject unmigrated databases at normal
startup. Never stamp an existing local-time database as UTC without conversion.
Do not automatically downgrade UTC timestamps. Restore the backup for rollback.
Test the migration on a restored copy before production use.

### Initialization

Refuse existing SQLite files and databases that contain tables.
The SQL Server or PostgreSQL database must already exist and be empty.
New database initialization creates the UTC schema and records its revision.
Use model metadata and bounded indexes for new databases on all backends.
Create UTC update triggers for new SQLite databases.
Create server tables, indexes, and the UTC revision in one transaction.
PostgreSQL support starts with new UTC databases. The historical local-time
migration supports only SQLite and MSSQL. Data transfer to PostgreSQL requires
a separate reviewed procedure that preserves identifiers and resets ID sequences.
Do not migrate an existing database during initialization.
Changing the backend selects a different database. It does not transfer data.

### SQLite restore validation

Restore through the SQLite backup API and check integrity.
Require exactly the supported Alembic head in `alembic_version.version_num`.
Reject missing, empty, older, unknown, or multiple revisions before creating the
destination database. For RDF restore with management data, validate the revision
before loading RDF or creating the preparation marker.
Do not infer compatibility from filenames or bundle metadata.
Keep legacy SQLite backup operations available. Migrate a separate legacy transfer
copy before CLI restore.

## Private configuration and worker authentication

Read private settings from `instance/conf/cred/mtw.secrets.ini`.
Do not load credentials from the main INI file.
Parse private values literally, including percent signs.
For frozen applications, resolve the private file beside the executable in `instance/`.

Use `[worker] API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD` for optional worker basic authentication.
Both processes load these worker credentials.
If both values are absent or empty, disable basic authentication.
If only one value is present, reject the configuration.
Set `[worker] API_STATUS = private` in the selected main INI files for both processes
to enforce worker token authentication. The loader defaults to `public` when this
setting is absent. Public mode bypasses both token and basic authentication checks.
Do not start the worker with `--relax`, which also bypasses these checks.

## Shared resources

Use the custom `FileSystemCacheMsgspec` backend for Flask-Caching in the MTW app.
Store MessagePack cache files in `instance/cache/` with `msgspec`.
Use `mmh3` for cache filenames. Compression is disabled by default.
Keep the Flask-Session cachelib backend and session directory separate.
Regenerate values on cache misses.

Keep MTW app templates in `src/application/templates/`.
Keep SPARQL templates in `src/shared/templates/sparql/`.
Both application factories register the shared template loader.
Preserve template names such as `sparql/stats/descriptor.sparql`.
For frozen executables, load templates from `templates/` beside the executable.
The Windows build copies both source template directories to this directory.

The descriptor view modal includes the structured `adview` as YAML text.
Use `sparql/descriptor_view_ag.sparql` to retrieve its concept and term rows.
Group rows in `application/modules/descriptor_view.py`.
Keep full concept URIs as IDs. Use `preferredConceptId` for the descriptor link.
Collect `preferredTerm` labels by language within each concept.
Collect `nonPreferredTerms` as separate English and configured target-language lists.
Do not infer translation pairs between nonpreferred terms.
Use YAML `null` for missing labels and notes. Use `[]` for empty term lists.
Keep concepts without terms. Return formatted text from `parse_adview`.
Use folded blocks for notes when folding preserves the text.
Read English notes from `meshv:scopeNote`, with English `mesht:scopeNote` as a fallback.
Read target-language notes and labels with the configured `TARGET_LANG` tag.
Show preferred concepts and terms first. Sort each remaining group by URI.
If a scalar has multiple values, use the first value in query order.
Fetch this view without a separate cache entry so edits do not leave stale data.

Keep configuration and runtime data in the project-root `instance/` directory.
For frozen executables, use `instance/` beside the executable.
Both processes use the instance `_data/out/` directory for exports.
Do not read an `EXP_DIR` configuration override. Use the same temporary directory
in both processes.
Preserve output filenames, compression formats, refresh intervals, and file locks.

## New translation listings

Read optional `[appconf] NEW_AFTER` from the main INI as a strict `YYYY-MM-DD`
date. Reject invalid dates during configuration loading. Load a configured date
as timezone-aware midnight UTC. An absent or empty value disables the date limit.
Apply `Audit.created >= NEW_AFTER` to all new-listing queries before grouping or
deduplication. Retain the `TARGET_YEAR` filter. Later edits and approvals must
not include additions from before this date. Keep the statistics unchanged.

The MTW app lists newly translated preferred concepts at `/new/list:Preferred`.
Require login. Read distinct descriptor IDs from concept audit records for
`TARGET_YEAR`, event `update_concept`, and the `NEW => ` detail prefix.
Include `updated`, `pending`, and `approved` states. Exclude rejected records.
Sort by the latest qualifying `Audit.created` timestamp for each descriptor,
newest first. Use the descriptor ID to order equal timestamps. Keep this order
after the RDF lookup. Edits and approval timestamps do not affect this order.
Resolve the IDs against current RDF preferred concepts and preferred terms.
Use the configured target language. Do not retain entries without a current
preferred translation or apply the ToDo result limit to this listing.
Keep the relational lookup in the MTW app. The worker must not read audit data.

List new preferred terms of nonpreferred source concepts at
`/new/list:nonPreferred`. Use the title `Non-Preferred concepts: preferred terms`.
Apply the same year, event, state, and newest-first rules. Use audit snapshots
because nonpreferred edits do not use the `NEW => ` detail prefix.
Require a target-language preferred term in the new snapshot and none in the
old snapshot. Skip missing or malformed snapshots and custom target concepts.
Deduplicate descriptor and concept pairs by their latest qualifying addition.
Use the exact pairs for the RDF lookup. Require a current source nonpreferred
concept with a target-language preferred term and no not-translatable flag.
Show each matching concept and its current translation under its descriptor.

List new translated scope notes of preferred source concepts at
`/new/list:ScopeNote`. Use the title `Preferred concepts: scope notes`.
Read `insert_scopeNoteTrx` audit events. Apply the same year, date, state,
deduplication, and newest-first rules to descriptor and concept pairs.
Exclude later note edits, English-note events, and custom target concept IDs.
Require the exact concept to be preferred in the current RDF and to have a
current scope note with the configured target-language tag. A translated
preferred term is optional. Reuse the descriptor result links and current labels.

List new translated scope notes of nonpreferred source concepts at
`/new/list:nonPrefScopeNote`. Use the title `Non-Preferred concepts: scope notes`.
Reuse the scope-note audit selection and ordering rules. Require the exact
descriptor and concept pair to have a current `meshv:concept` relation and no
`meshv:preferredConcept` relation. Require a current target-language scope note.
A translated preferred term is optional.

The statistics show a net change from the initial totals. The listing shows
recorded additions that still have translations. Imports, removals, repeated
additions, and the statistics refresh interval can produce different counts.

## Concept proposal rejection

Use the event stored in the audit record to select the automatic rollback.
Supported rollbacks cover `set_notrx`, concept insertions and deletions, scope
note deletions, and source note insertions, updates, and deletions.
Resolve the audit only after the rollback succeeds. If it fails or a required
snapshot is missing, keep the audit status, resolver, and review comment unchanged
so the operation can be retried.

For `set_notrx`, clear the not-translatable flag and restore the previous
target-language terms from the audit snapshot in one SPARQL batch.
Restore their saved identifiers, relationships, and metadata.

## Concept source notes

Store Concept source notes in `mesht:sourceNote` with the configured `TARGET_LANG`
language tag. Edit the value below the translated scope note in the scope note
modal. Use a two-row field with a 2000-character limit.

Save source notes independently from scope notes. An empty changed value deletes
only the source note with that language tag. Preserve other language values.
An unchanged field does not cause an update.

Use the existing note permissions, descriptor locks, and audit workflow.
Record insert, update, and delete events. Restore the previous value when a
source note proposal is rejected.

## Security and operations

Use `Flask-Limiter` for request limits.
Limit login POST requests to 10 per minute for each client address.
Use in-process rate limit storage for the single MTW app server process.
Rate limit counters reset when the process restarts.
Before adding MTW app server processes, configure a shared rate limit backend.
Allow access to the MTW app server only through the trusted reverse proxy in production.
The proxy must replace forwarded client address and scheme headers.

Production startup rejects disabled CSRF protection and insecure session or CSRF cookies.
Development settings require debug mode or the explicit `--relax` option.
Use POST with a CSRF token to allocate a custom concept identifier.

Revalidate each database account before each protected request.
Invalidate the session if the account is removed, disabled, or locked.
Invalidate the session if the username, password hash, or role changes.
Revalidate the configured administrator credentials in the same way.

Allow descriptor lock changes for contributors, editors, managers, and administrators.
Allow managers and administrators to override another user's descriptor lock.
Descriptor locks are advisory flags that show who is working on a translation.
The server does not reject concept or note edits, proposals, or proposal resolution
because another user owns the descriptor flag. The edit modals retain ownership
conditions on proposal and save controls. They also hide and disable an editor's
concept deletion control when another user owns the flag.
Keep the flag visible and retain the ownership rules for changing the flag itself.
While the database maintenance lock exists, reject descriptor lock changes,
concept and note edits, custom concept identifier allocation, and audit approval
or rejection. Enforce this lock on the server before changing RDF or audit status.

Serialize custom concept identifier allocation with exclusive creation of
`_cpid.lock` in the configured temporary directory. Keep the lock through the
counter read, SPARQL lookup, SPARQL update, and counter write. Return HTTP 409
if another allocation holds the lock.

Acquire worker processing locks with exclusive file creation.
Keep the lock until statistics processing and export conversion finish.
For both allocation and worker processing, release the lock on exceptions.
After abrupt process termination, check for a stale lock before starting another operation.

In debug mode, also write a separate debug log file.
Do not log request headers or request environments.

Validate SPARQL structural inputs before sending a query or update.
Allow source MeSH identifiers in `SOURCE_NS`.
Allow custom UUIDs in the configured `TARGET_NS` for each target language.
Retain support for legacy Czech identifiers in `TARGET_NS` for compatibility.
Legacy Czech identifiers use `cze` followed by seven ASCII digits, such as
`cze0074248`. Preserve existing identifier values during updates.
Allow only the supported predicate names, relationships, operations, languages,
and object types. Reject invalid structural inputs with HTTP 400.
Use the shared SPARQL Jinja filters to serialize complete RDF literals and resources.
Do not add quotation marks around serialized terms.
Keep text normalization separate from RDF serialization. Encode each value once.
Do not insert request values into SPARQL comments.
Preserve Lucene search syntax inside the serialized SPARQL search literal.

## Management CLI

Register `mtw` through `[project.scripts]` with setuptools packaging.
Use `app` for the Flask GUI and `worker` for its separate processing service.
Keep existing source entry scripts as compatibility entrypoints.

Use the same management services on native Windows, Linux, and in Docker.
Keep Docker build, lifecycle, remote contexts, and transport outside `mtw`.
Use Fuseki `/$/ping` for readiness. Do not add a replacement health protocol.

Use [Management CLI](../docs/cli.md) as the authoritative command, option,
environment-variable, and configuration reference.
Use explicit instance paths outside the source checkout.

### RDF storage and lifecycle

Resolve the server JAR as `FUSEKI_HOME/fuseki-server.jar`.
Use the selected instance's `conf/mesh.ttl` as the default assembler in every
deployment. Package this file and copy it during instance preparation without
replacing an existing file. Preserve explicit assembler overrides.
Keep the assembler filename and dataset storage paths unchanged during annual updates.
Treat the effective `[sparqlconf] SPARQL_DATASET` as authoritative. Require the
assembler's `tdb2:location` to equal `databases/<SPARQL_DATASET>` and its
`text:directory` to equal `indexes/<SPARQL_DATASET>`. Require a matching
`fuseki:name`. Reject mismatches without editing the assembler or accessing storage.
Accept a dataset name that starts with an ASCII letter or digit and contains
only ASCII letters, digits, underscores, hyphens, and periods.
Generated runtime assemblers are derived files. They do not replace the maintained
`instance/conf/mesh.ttl`.
Pass `FUSEKI_BASE` through the server child's environment without mutating the
parent environment. Keep the distribution and runtime directories separate.
Resolve `FUSEKI_BASE` before assembler storage paths. Default an unset base to the
command's original working directory. Run every Jena child with its runtime base
as both `FUSEKI_BASE` and its working directory. Create that directory when needed.
Resolve CLI input and output paths before starting children. Resolve explicit
RDF input filenames from the selected instance's `_data/imports/rdf`
directory. Apply this rule to `--mesh`, `--translations`, and RDF `--backup`
when the argument has no directory component. Do not search the current directory.
Keep paths with directory components relative to the caller. Keep configured
`MESH_FILE` relative to the selected INI directory.
Keep relative paths in the maintained assembler platform agnostic, such as `databases/mesh` and
`indexes/mesh`. Native service definitions must use the same storage base.
For anonymous development UI mode, use a separate `mtw-dev` directory under the
resolved base. Preserve service security files.
Generate a separate UI assembler with absolute resolved storage paths so that the
isolated UI runtime directory does not change the selected triplestore or text index.

Use operating-system file locks for local storage on Windows and POSIX systems.
Hold RDF locks through loading, indexing, dumps, and the complete server lifetime.
Acquire RDF locks before instance locks when both are needed.
Stop all writers before offline maintenance. CLI app and worker processes hold
instance lifetime locks. Maintenance also exposes the existing `_lockdb.lock` flag.
Do not treat that flag as a replacement for stopping legacy or external writers.
Before offline RDF commands and full backup, check the existing Fuseki health
endpoint before taking storage locks or preparing inputs. Refuse a responding
endpoint and inconclusive checks. Continue only on connection refusal. Preserve
the read-only completed `rdf ensure` path. Keep storage locks because the health
check cannot prevent a concurrent server startup or detect another endpoint.
Retain incomplete destinations and previous storage for operator recovery.

Use explicit `clean`, `restore`, and `update` preparation operations.
Require unused triplestore and text index destinations. Do not clear storage automatically.
Before moving or clearing storage, require stopped services and a verified backup.
Permit explicit `--retry` for failed `rdf clean`, `rdf restore`, and `rdf update`
preparations in the same storage. Require a regular `preparing` marker and no
`ready.json`. Refuse completed and unmarked datasets. Under the existing storage
lock and stopped-Fuseki check, retain failed files in unique sibling directories
before restarting preparation. This recovery path does not require a separate
backup because it retains all failed files. Preserve the `.operation.lock` inode.
Move the failure marker last so that interrupted retention remains retryable.
Do not enable retry through normal `rdf ensure` startup.
Native annual updates retain the dataset paths and runtime base.
Build the text index after loading RDF. Preserve the existing search fields and analyzers.
Normal startup does not reload RDF. Reject mismatched prepared RDF metadata.
Record the prepared input checksum and year in the selected triplestore's `ready.json`.
For `rdf clean`, initial `rdf ensure`, and `rdf update`, detect four-digit
versioned MeSH URI prefixes in the English N-Triples or Turtle input.
Normalize them to `http://id.nlm.nih.gov/mesh/` in a temporary
gzip copy before loading. Share the streaming replacement implementation with
`src/tools/update-ns.py`. Preserve the original input and record its checksum.
Require a local MeSH input file and validate the normalized RDF.

Accept plain and gzip-compressed N-Triples and Turtle for English MeSH and
reviewed translation imports, including configured `MESH_FILE` inputs.
Identify Turtle by its `.ttl` suffix after removing an optional `.gz` suffix,
case insensitively. Stream English Turtle through Jena RIOT to temporary
gzip-compressed N-Triples before applying the shared namespace normalization.
Record the original input filename and checksum. Retain the original file.
Load translation imports and restore inputs with Jena directly.
Restore must not normalize namespaces. Turtle and N-Triples represent a single
default graph; retain N-Quads support for datasets with named graphs.
Keep existing backup output formats unchanged.

For N-Triples `rdf update --backup` input, use `mtw.splitter` to extract
`http://www.medvik.cz/schema/mesh/vocab/#` predicates from N-Triples.
Reject N-Quads in the legacy splitter before creating output.
The management CLI also accepts full Fuseki `.nq` and `.nq.gz` backups through
`rdf update --backup`. Use the existing RDFLib dependency with a streaming store
to extract only default-graph translation predicates. Do not retain the complete
dataset in memory or import old English triples or named graphs into the update.
Reject malformed inputs and backups without default-graph translations.
For Turtle `rdf update --backup` input, stream Jena RIOT output to temporary
gzip-compressed N-Triples and use the existing translation splitter.
Remove temporary conversion files on success or failure. Do not retain the
complete graph in memory. Do not extend the standalone splitter's input formats.
Keep `src/tools/mesh-nt2trx.py` as a compatibility entrypoint to this splitter.
Reject inputs without translation triples. Accept reviewed translation exports
and standalone splitter output through `--translations`.
The triplestore's `missing-source.tsv` report lists translation references without
English statements in the default graph. Do not delete these references or change
the management database during annual RDF updates. Review namespace changes separately.
The explicit `update-year` operation updates the host INI and retains year history.

### CLI configuration and lifecycle

Resolve CLI settings in this order: explicit arguments, environment, selected INI,
then defaults. Keep credentials in the existing private INI.
Do not read `.env` in native commands.
Use `INSTANCE/conf/mtw.ini` as the default active configuration for management,
app, and worker commands, including packaged compatibility launchers.
Compatibility launchers retain instance-relative explicit `--config` paths.
When `--config` is omitted, use the shared resolver and its environment precedence.
Treat `mtw-dist.ini` as an installation template only. Do not select it implicitly
at startup. Reject a missing selected INI before starting the app or worker.
Report its path and an `mtw instance prepare` instruction.
Instance preparation copies missing defaults, preserves existing files, and assigns
runtime ownership. It does not initialize databases or create credentials.

Create a private temporary INI when command overrides require it. Remove it after
completion. Preserve the selected INI except during explicit restore or `update-year`.
Compose supplies `MTW_WORKER_HOST_URL`, `MTW_SPARQL_HOST`, `MTW_SPARQL_DATASET`,
`MTW_DATABASE_TYPE`, `MTW_SQLITE_DB`, `MTW_API_STATUS`, `MTW_CSRF_COOKIE_SECURE`,
and `MTW_SESSIONS` as explicit INI overrides.
Also support these settings for native execution.

Use the maintained RDF assembler for normal operations. Invoke Java
directly without Windows batch scripts or a shell. Resolve JVM options from
`--java-options`, then `[management] JAVA_OPTIONS`, then an empty value.
The command-line value replaces the INI value, including an explicit empty value.
Split options with `shlex.split` and insert them after the Java executable for
Jena tools and direct Jena JAR calls. Do not expand shell expressions.
The supplied INI template documents `--add-modules=jdk.incubator.vector` as an
optional setting.
Resolve the Java executable in this order: `--java`, `MTW_JAVA`,
`[management] JAVA`, `JAVA_HOME`, then
`java` on `PATH`. Resolve `JAVA_HOME` to `bin/java.exe` on Windows or `bin/java`
on Linux. If the selected executable fails, do not try a lower-priority setting.
During normal termination,
forward termination to Java and wait for shutdown before releasing the triplestore lock.
Remove partial output after interrupted streamed dumps.

### Existing RDF storage

Require separate, non-nested triplestore and text index paths.
Keep the operation lock, preparation markers, and `missing-source.tsv` in the
selected triplestore directory. Use the same resolved storage for loading,
indexing, serving, and backups. Select one assembler file; do not expand wildcard paths.
Reject obsolete `ASSEMBLER_PATHS` and `DATA_DIR` settings.
Reject incomplete legacy preparation at the runtime base. If legacy preparation
metadata and storage exist there, refuse to initialize a different triplestore
beside them. Retain the old storage for recovery. Restore a full backup into the
required dataset layout before using storage from a different legacy layout.

Resolve assembler storage for RDF commands and full backups. Instance initialization
may read an existing assembler to check RDF generation metadata for cache invalidation.
Other instance, application, worker, database, and health commands must not require
a local assembler. In every deployment, serve and backup accept existing
`Data-NNNN` TDB2 generations
without `ready.json`. This layout check does not replace Jena's triplestore validation
or lock. Reject a `preparing` marker even when a generation is present.
Serving requires an existing Lucene segments file. Do not initialize a missing
triplestore or text index during serve or backup. Do not create preparation metadata
in an existing unmarked triplestore. Full backup records unknown RDF year and source
namespace when no preparation metadata exists. `ensure` must refuse to assert a
year or source-namespace match for an unmarked triplestore. Keep standalone service
control in PowerShell or the operating system service manager.

Use the `mtw` CLI directly for Docker management and service commands.

## Packaging

Use Python 3.12, Java 21, and matching Jena/Fuseki 5.6.0 in the Docker image.
Verify Jena archives against published SHA512 checksums during the build.

### Windows

Write application executables to `dist/` and standalone tools to `dist/tools/`.
Build `dist/mtw.exe` from `src/mtw/__main__.py`. Include the database migrations,
PostgreSQL runtime modules, and public preparation defaults under `mtw/defaults`.
Bundle `mtw-dist.ini` instead of the local `mtw.ini`. During instance preparation,
use this distribution configuration only when no packaged `mtw.ini` exists.
Preserve an existing target configuration. Bundle only the public configuration
files listed by the build and the `resources/pyuca` and `resources/mtw` data. Exclude credentials,
databases, and runtime counters.
CLI application contexts set `MTW_INSTANCE_DIR` in the Flask configuration so
shared path resolution honors the selected instance in frozen executables.
Retain executable-relative paths for legacy contexts without this setting.
Copy resources, templates, and static files. Copy these configuration resources
to `dist/instance/conf/`:

- `instance/conf/norm_chars_table.tsv.txt`
- `instance/conf/mtw-dist.ini`
- All `instance/conf/mesh_tree_top_*.json` files

Require at least one `mesh_tree_top_*.json` source file. Stop the build if a required
source file is missing or a copy fails.

Use `instance/resources/mtw/structure.json` as the authoritative JSON export
structure example. Include `resources/mtw` in distribution resources and packaged
preparation defaults. During instance preparation, copy the selected instance's
`resources/mtw/structure.json` to `_data/out/structure.json` when the destination
is missing. Preserve an existing destination. The management download link serves
this output copy.

## Verification

Follow the quality checks in `AGENTS.md` and the commands in `README.md`.
Block external service calls in unit tests.
Verify the app/worker import boundary, authentication, dispatch, paths, and outputs.
Verify Windows packages separately before production deployment.
Use synthetic data and disposable storage for Docker smoke tests.
Cover preparation, search, persistence, locking, and SQLite preservation.
For complete installations, also cover credentials, restart, backup, restore,
and annual updates.
