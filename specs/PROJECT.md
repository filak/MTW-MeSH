# MTW-MeSH project constraints

This specification defines internal architecture and implementation constraints
for the 1.8.0 major release baseline.
Follow [AGENTS.md](../AGENTS.md) for change policy and quality checks.
Use [README.md](../README.md) for developer setup and links to operator guides.
Use [docs/cli.md](../docs/cli.md) for the public CLI and configuration reference.
Keep operating procedures in `docs/` and conceptual workflows in the
[wiki](https://github.com/filak/MTW-MeSH/wiki).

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
Preserve stored resource identifiers during updates.

## Runtime and source layout

For native development, run the MTW app and worker on the Windows host.
The CLI owns both Waitress lifecycles. Keep Waitress out of the Flask factories.
Waitress 3.0.2 `serve()` returns no server handle. On a single socket,
`run()` stops the task dispatcher on KeyboardInterrupt but leaves the listener
open. A loopback connection succeeded after `serve()` returned with garbage
collection disabled. Use `create_server()` and explicitly close the listener
before releasing the storage lock. Convert SIGTERM, SIGINT and Windows
SIGBREAK to KeyboardInterrupt and restore previous handlers on exit.
See the [entry point](https://github.com/Pylons/waitress/blob/v3.0.2/src/waitress/__init__.py)
and [server loop](https://github.com/Pylons/waitress/blob/v3.0.2/src/waitress/server.py).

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

Use `compose.yaml` for development Fuseki and `compose.install.yaml` for a complete
installation on Docker Desktop or Linux Docker Engine.
Keep app, worker, and Fuseki in separate services.
Build one versioned complete-installation image on `app`; other services reuse it.
Use a remote Git tag or full commit, defaulting empty `MTW_VERSION` to `1.8.0`.
Permit explicit local source contexts for unpublished changes.

Share one optional `.env` and safe `.env.example` between Compose installations.
Keep only build, storage, ports, and numeric runtime identity settings there.
Require instance preparation and mount the host `instance/conf/mtw.ini`.
Read preparation year, source namespace, and optional `[rdf] MESH_FILE` from this INI.
Validate configuration and preparation metadata before loading RDF.
Supply overrides through the shared CLI configuration resolver.

Keep development SQLite on the host. Complete installations use a named SQLite volume
overlaid at `instance/db` and no separate SQL server service.
Bind-mount instance files, read-only RDF inputs, and portable backups.
Share exports and temporary locks between app and worker.
Publish development Fuseki on loopback with an isolated anonymous administration UI.
Keep the complete-installation Fuseki administration UI disabled.
Keep CSRF enabled and mount private configuration.
Use loopback HTTP with app `--relax` only for local evaluation.

Run initialization dependencies and readiness checks before app startup.
Preserve configuration, credentials, keys, and the concept counter across restarts.
Create an empty counter only for a new database when no counter exists.
Write the initial administrator password to a private file without printing it.
Refuse replacement initialization when an existing instance loses its SQLite file.
Use a fresh RDF volume for annual preparation and retain the previous volume.
Invalidate derived caches when the RDF generation changes.

### Instance data paths

Use `MTW_INSTANCE_DIR` for the instance root, defaulting to `./instance` for
native commands. Resolve `MTW_DATA_DIR` from the environment, defaulting unset
or empty values to `<instance>/_data`. Use one resolver for management commands,
standalone tool paths, preparation, exports, and translation lookups.
Do not use the historical `Settings.data_dir` triplestore field for instance data.
Keep configuration, resources, SQLite, logs, caches, sessions, and locks in the instance.
Keep Fuseki storage under the separately resolved `FUSEKI_BASE`.
Keep the obsolete `[management] DATA_DIR` setting rejected.
Compose uses `MTW_DATA_DIR` as a host bind source at `/app/instance/_data`.
Preserve the read-only RDF initializer data mount and writable lookup overlay.
Preparation creates data directories and assigns ownership without moving existing files.

### Backup storage

| Instance directory | Purpose |
| --- | --- |
| `_data/imports/db`, `_data/imports/rdf` | Read-only inputs, mounted under `/input` |
| `_data/backups/db` | Standalone SQLite `.bak` files |
| `_data/backups/rdf` | Full RDF dumps |
| `_data/backups/sets` | Matching portable backup sets |

Create these directories during preparation. Mount the backup parent at `/backups`.
Refuse existing backup destinations. Take portable backups with writers and Fuseki stopped.
Include an integrity-checked SQLite copy, full RDF dump, default-graph translations,
configuration, resources, administrator keys, counter, version metadata, and checksums.
Exclude sessions, caches, mutex files, the maintenance flag, and generated exports.
Verify checksums and SQLite schema before restoring into unused storage.
Use native backend procedures for MSSQL and PostgreSQL restores.
Keep matching snapshots for rollback.

## Processing boundary

The MTW app requests statistics and exports through the worker HTTP API.
The worker runs each operation in its request thread. There is no job queue.

Preserve the existing API paths, HTTP methods, authentication, and response bodies.
Use the single `mtw` entry point. Preserve server CLI options, default ports, and version values.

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

### Schema revisions

Use Alembic for explicit schema changes through the management CLI.
Never migrate during startup, instance preparation, or RDF preparation.
Validate the supported Alembic head at normal startup.
Each revision must define its validation and backend constraints.

### Initialization

Refuse existing SQLite files and databases that contain tables.
The SQL Server or PostgreSQL database must already exist and be empty.
New database initialization creates the UTC schema and records its revision.
Use model metadata and bounded indexes for new databases on all backends.
Create UTC update triggers for new SQLite databases.
Create server tables, indexes, and the UTC revision in one transaction.
Do not migrate an existing database during initialization.
Changing the backend selects a different database. It does not transfer data.

### SQLite restore validation

Restore through the SQLite backup API and check integrity.
Require exactly the supported Alembic head in `alembic_version.version_num`.
Reject missing, empty, older, unknown, or multiple revisions before creating the
destination database. For RDF restore with management data, validate the revision
before loading RDF or creating the preparation marker.
Do not infer compatibility from filenames or bundle metadata.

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
Reject empty and unknown values at startup. Accept `public` and `private` without
regard to case. Reject requests if the runtime mode is invalid.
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

Build the descriptor modal's YAML `adview` from `sparql/descriptor_view_ag.sparql`
in `application/modules/descriptor_view.py`. Return formatted text from `parse_adview`.
Keep full concept URIs, `preferredConceptId`, labels by language, and separate English
and target `nonPreferredTerms` lists. Do not infer translation pairs.
Preserve concepts without terms, YAML `null` values, and empty lists.
Read English `meshv:scopeNote` with English `mesht:scopeNote` fallback.
Use `TARGET_LANG` for target labels and notes. Order preferred resources first,
then by URI. Select the first query value for scalars. Fold notes only when text
is preserved. Do not cache this view separately.

Keep configuration and runtime data in the project-root `instance/` directory.
For frozen executables, use `instance/` beside the executable.
Both processes use `<MTW_DATA_DIR>/out/` for exports. The default is the
instance `_data/out/` directory.
Use the same temporary directory in both processes.
Preserve output filenames, compression formats, refresh intervals, and file locks.

## New translation listings

Require login. Select audit additions across all target years in the MTW app.
Use `NEW_AFTER` to define the editorial period. Do not filter these listings by
`TARGET_YEAR`. Keep `TARGET_YEAR` for recording work against the annual edition.
The worker must not read audit data.
Parse optional `[appconf] NEW_AFTER` as strict `YYYY-MM-DD` at midnight UTC.
Reject invalid dates at configuration load. An absent or empty value disables the date cutoff.
Apply `Audit.created >= NEW_AFTER` before grouping or deduplication.
Include `updated`, `pending`, and `approved` states. Exclude rejected records.
Order by the latest qualifying addition, newest first, then descriptor ID.
Preserve this order after RDF lookup. Later edits and approvals do not change selection dates.
Limit each SQL selection and each RDF query to 1000 results.
Apply the SQL limit after date and state filtering and ordering.
For preferred terms and scope notes, group additions before the SQL limit.
For nonpreferred terms, limit audit rows before snapshot validation and deduplication.
For nonpreferred translation-term additions, also limit expanded term selections to 1000.
Invalid snapshots, duplicate additions, and current RDF checks can reduce the listing size.
An absent or empty `NEW_AFTER` permits all dates but retains the limits.

| Route | Selection contract |
| --- | --- |
| `/new/list:Preferred` | `update_concept` with `NEW => ` detail; distinct descriptors with a current preferred translation |
| `/new/list:nonPreferred` | `update_concept` snapshots contain a target preferred term only in the new snapshot; exact source nonpreferred descriptor/concept pairs; no not-translatable flag |
| `/new/list:ScopeNote` | `insert_scopeNoteTrx`; exact source preferred descriptor/concept pairs with a current target scope note |
| `/new/list:nonPrefScopeNote` | Same note events; exact source nonpreferred descriptor/concept pairs with a current target scope note |
| `/new/list:nonPrefTermsPreferred` | `update_concept` snapshots contain a new target `N` term ID absent from all old terms; exact source preferred descriptor/concept/term triples with a current target nonpreferred term |
| `/new/list:nonPrefTermsNonPref` | Same term additions; exact source nonpreferred descriptor/concept/term triples with a current target nonpreferred term |

Deduplicate descriptor/concept pairs by their latest qualifying addition.
Skip missing or malformed snapshots and custom target concepts in snapshot and
scope-note selections. Resolve current RDF values with `TARGET_LANG`.
Scope-note listings do not require a translated preferred term.
Use the same descriptor row layout for preferred-term and preferred-scope-note listings:
show the English descriptor label, its target preferred term when available, and descriptor ID.
Use the same concept row layout for nonpreferred-term and nonpreferred-scope-note listings:
show the concept's English preferred term when available and its concept ID.
Show its target preferred term when available. Keep separate concepts
under one descriptor as separate rows, including concepts without a translated preferred term.
In the nonpreferred-scope-note listing, use `text-success` for the descriptor name
when its preferred concept has a current target-language preferred translation.
Use the concept row layout for both nonpreferred translation-term addition listings.
Show one row per added term. Put that term's current target label in brackets.
Identify additions by full term URI (`rt`) in complete old and new audit term lists.
Require valid term URIs. Exclude edits and preferred-to-nonpreferred role changes of existing terms.
Deduplicate descriptor/concept/term triples by their latest qualifying addition.
Resolve the current concept role and `mesht:term` membership in RDF. Exclude not-translatable concepts.
Link positive NonPrefTerms additions in both Concepts-Preferred and Concepts-NonPref statistics.
Statistics measure net change from initial totals. Listings measure recorded additions
that still have translations. Their counts can differ.

## File mutexes

Use `mtw.locking.exclusive()` for storage, editing, identifier allocation,
proposal resolution, and worker processing mutexes. Use non-blocking
operating-system locks on Windows and POSIX systems. Each acquisition must
open a separate handle to the same persistent file on shared storage.
Exclude competing threads and independent processes for the full operation.

Only the operating-system lock establishes ownership. Never use file existence
to determine whether a mutex is busy. Never unlink or replace a mutex file.
Release the lock and close the handle on all exit paths, including exceptions.
If the owner process terminates, the operating system releases the lock.
The next operation must be able to acquire it without manual file cleanup.
Distinguish contention from storage and permission errors.

Keep the `_lockdb.lock` maintenance flag and the RDF `preparing` and
`ready.json` markers separate from mutexes. Their state persists across
process termination. Follow the maintenance and recovery rules before
changing or removing them.

## Proposal permissions

Record contributor edits to concepts, scope notes and source notes as `pending`
regardless of the submitted `propose` value. Only editors, managers and
administrators can save these edits directly. Contributors can still save
descriptor notes directly.

## Concept proposal rejection

Serialize approval and rejection by proposal UUID. All web processes that
resolve the same proposals must share the temporary directory. Acquire the
mutex on `_proposal_<apid>.lock` with the lowercase UUID before reading the
audit record. Hold the lock through RDF rollback and the audit commit.

Require one pending concept or descriptor record with no resolver. Check the
state and resolver again in the SQL update. Roll back the SQL transaction if
the update does not affect exactly one row. Return HTTP 409 for contention,
ambiguous identifiers, or conflicting decisions. Keep descriptor unlocking
separate from proposal resolution.

For scope and source notes, compare each submitted original with the uncached
RDF literal for that concept, predicate and language before the first write.
Use the exact RDF value as `old`. Store the proposed value as `new`, the
language as `lang`, and `rdf_verified: true` in the audit parameters.
Use a conditional SPARQL update and confirm the result with a fresh read.

Use the event stored in the audit record to select the automatic rollback.
Compare current RDF with the proposed state before restoring the previous
state. Require verified note snapshots. Compare concept relationships, notes,
deletion state and terms without relying on term order. For `set_notrx`,
require the flag, no target term links and no reuse of the previous term URIs.
If the state differs, the previous value is already present, or verification
fails, warn the reviewer and leave the proposal pending for review.

Serialize concept edits and automatic rollback with the mutex on
`_concept_<hash>.lock` in the shared temporary directory.
Use the SHA-256 digest of the concept URI.
Acquire this lock after the proposal or identifier lock when both are needed.
This lock covers MTW writers that share the same temporary directory.
Supported rollbacks cover `set_notrx`, concept insertions and deletions, scope
note deletions, and source note insertions, updates, and deletions.
Resolve the audit only after the rollback succeeds. If it fails or a required
snapshot is missing, keep the audit status, resolver, and review comment unchanged
so the operation can be retried.

For `set_notrx`, clear the not-translatable flag and restore the previous
target-language terms from the audit snapshot in one SPARQL batch.
Restore their saved identifiers, relationships, and metadata.

## Submitted translation terms

Before writing a concept edit, check all submitted preferred and nonpreferred
translation terms for duplicate labels. Compare labels after the existing input
normalization, Unicode case folding, and NFC normalization. Ignore case and
preserve accents. Exclude empty labels and terms marked for deletion.
Skip every submitted term in each duplicate group. Save the remaining operations
and list each distinct skipped spelling once in a flashed warning.
Leave stored values unchanged
for skipped existing terms. Do not select a preferred term automatically.
If skipping duplicates leaves no term operations or does not leave exactly one
nonempty preferred term, flash a warning and save no RDF or audit changes.
Check surviving operations against the persistent translation lookup under the
translation write mutex. Exclude only the term resources being replaced or
deleted. Recheck after skipping an operation because its original value remains
stored. Keep descriptors and qualifiers in separate uniqueness groups.
Do not store comparison keys in RDF.

## Persistent translation lookup

Use a rebuildable SQLite lookup in `<MTW_DATA_DIR>/lookups/<dataset>.sqlite3`.
The default data directory is `instance/_data`.
Use Python `sqlite3` with short transactions and separate connections per
operation. This derived storage is independent of the management database and
its Alembic schema. Keep it outside the general cache directory.
Index group, target language, and the normalized comparison key. Store original
labels and term, concept, and descriptor URIs. Store whether each term is preferred
in its concept. Preserve multiple existing matches. Rebuild lookups from older
schema versions before use.
Use Unicode NFC normalization and case folding without removing accents.
Apply the configured character and whitespace normalization to lookup keys.

Build the lookup from the loaded default graph with an offline Jena query.
Select active descriptors, qualifiers, concepts, and translation terms, including
custom target concepts. Include preferred and nonpreferred target-language terms.
Report existing duplicate key groups without removing imported translations.
After every successful lookup rebuild, execute the packaged duplicate-analysis
SQL and publish a timestamped CSV in the lookup directory. Use UTC with
microseconds in the filename and UTF-8 with a byte order mark for the content.
Stream rows through a read-only SQLite connection. Publish the report only after
writing completes. Never overwrite an existing report. Include the header when
no duplicate groups exist. Log the report path and retain previous reports.
Keep the standalone diagnostic query aligned with the packaged query.
The authenticated `todo/list:duplicates_sql` listing reads duplicate groups from
this lookup through the packaged SQL. It makes no RDF requests. Show each group's
comparison key and distinct term count. Link each matching stored spelling and
descriptor identifier to its descriptor. Use `text-success` for preferred terms.
Keep descriptors and qualifiers separate. Exclude repeated references to the same
term within one descriptor from the displayed links. Reject unavailable, stale,
or pending lookups instead of showing an empty result.
Recreate the lookup after `clean`, `restore`, `update`, and initial `ensure`.
Publish it before `ready.json`. Keep completed `ensure` read-only.
Provide `rdf rebuild-lookup` for existing datasets and synchronization recovery.
Require stopped Fuseki and app/worker instance locks for offline rebuilding.

Serialize complete translation edit sequences with the lookup's operating-system
mutex. Acquire it after the concept mutex. Keep SQLite transactions short.
Before each RDF term write, commit the affected concepts as pending in the lookup.
After a successful update, read the current RDF without a cache and replace the
affected entries in one SQLite transaction. Clear pending state in that transaction.
Include deletions, concept removal, not-translatable changes, and proposal rollback.
Do not resolve a proposal if lookup synchronization or a uniqueness check fails.
Keep the lookup pending after failed or indeterminate RDF writes and failed reads.
Block term edits for missing, incompatible, incomplete, or pending lookups.
Validate the dataset generation, namespace configuration, language, and
normalization identity. Retain the previous lookup file until the replacement
has been built and validated.
External RDF changes require an explicit rebuild. Share a writable lookup
directory between RDF preparation and the app in Docker. Do not initialize a
management database engine in the worker.
Keep the RDF initializer's instance mount read-only. Overlay only the lookup,
temporary-lock directory, logs, and the `.app.lock`, `.worker.lock`, and
`.setup.lock` files as writable. Instance preparation creates these mutex files
without replacing existing inodes.

## Concept source notes

Store concept source notes in `mesht:sourceNote` with `TARGET_LANG`.
Save them independently from scope notes. Limit input to 2000 characters.
An empty changed field deletes only that language value. An unchanged field writes nothing.
Use note permissions, descriptor locks, and audit insert, update, and delete events.
Restore the previous value when a source note proposal is rejected.

## Security and operations

Use `Flask-Limiter` for request limits.
Limit login POST requests to 10 per minute for each client address.
Use in-process rate limit storage for the single MTW app server process.
Rate limit counters reset when the process restarts.
Before adding MTW app server processes, configure a shared rate limit backend.
Allow access to the MTW app server only through the trusted reverse proxy in production.
The proxy must replace forwarded client address and scheme headers.
The bundled app uses Waitress to trust one explicit direct peer IP
(`APP_TRUSTED_PROXY`). Trust only the last forwarded client address and the
scheme. Clear untrusted proxy headers. Never install ProxyFix in the factories.
`SERVER_NAME` selects the public host independently. Waitress sets the script
root from the configured prefix. Request logs use `request.remote_addr`.

Production startup rejects disabled CSRF protection and insecure session or CSRF cookies.
Development settings require debug mode or the explicit `--relax` option.
Use POST with a CSRF token to allocate a custom concept identifier.

Revalidate each database account before each protected request.
Invalidate the session if the account is removed, disabled, or locked.
Invalidate the session if the username, password hash, or role changes.
Revalidate the configured administrator credentials in the same way.

Descriptor locks are advisory for server-side edits and proposal resolution.
Contributors, editors, managers, and administrators can change locks.
Managers and administrators can override another user's lock.
Keep the flag visible and ownership conditions on modal proposal, save, and editor
deletion controls. The database maintenance lock must reject descriptor lock changes,
concept and note edits, custom identifier allocation, and audit approval or rejection
on the server before changing RDF or audit status.

If an audit write fails after an RDF change, log the descriptor and event.
Tell the user that the RDF changed and the audit write failed.
Do not show a success message for that change.

Serialize custom concept identifier allocation with the mutex on
`_cpid.lock` in the configured temporary directory. Keep the lock through the
counter read, SPARQL lookup, SPARQL update, and counter write. Return HTTP 409
if another allocation holds the lock. Allocate only when the uniqueness lookup
returns an empty bindings list. Return HTTP 503 for a missing or malformed
lookup result. Keep the counter unchanged in this case.

Use one mutex on `_stats.lock` in the shared temporary directory for statistics,
lookup generation, and exports. Hold the lock through processing and export
conversion. Use the same mutex path for application and worker status checks.

In debug mode, also write a separate debug log file.
Do not log request headers or request environments.

Validate SPARQL structural inputs before sending a query or update.
Allow source MeSH identifiers in `SOURCE_NS`.
Allow custom UUIDs in the configured `TARGET_NS` for each target language.
Allow only the supported predicate names, relationships, operations, languages,
and object types. Reject invalid structural inputs with HTTP 400.
Use the shared SPARQL Jinja filters to serialize complete RDF literals and resources.
Do not add quotation marks around serialized terms.
Keep text normalization separate from RDF serialization. Encode each value once.
Do not insert request values into SPARQL comments.
Preserve Lucene search syntax inside the serialized SPARQL search literal.

## Management CLI

Register `mtw` through `[project.scripts]` with setuptools packaging.
Dispatch `mtw tools` without loading instance configuration. Configure the same
rotating `logs/mtw_cli.log` handler under the selected instance as managed commands.
Tools may create the log directory without preparing an instance.
Use standard logging for operational phase boundaries, outcomes, and elapsed time.
During long RDF or tool phases, report activity every 30 seconds from a temporary
reporter thread. Stop and join it on success, failure, or interruption.
Report real download page counts when available. Do not invent progress percentages.
Cover input checksums, validation, conversion, flattening, namespace normalization,
tool processing, loading, text indexing, lookup rebuilding, exports, and downloads.
Keep RDF output streams free of progress text.
Resolve its instance and data roots without reading the INI. Bare tool input
filenames and output prefixes use `<MTW_DATA_DIR>/imports/rdf/`; relative paths
with a directory resolve from `<MTW_DATA_DIR>`. Preserve absolute paths.
Create missing output parents.
The inactive downloader uses `mesh_inactive.ttl` in the same import directory.
Enumerate inactive resource URIs with a grouped SELECT query that returns each
resource's triple count. Order by `STR(?s)` and use `FILTER(STR(?s) > last_uri)`
for the next page. Serialize the cursor as an RDF literal. Require URI subjects
and strictly increasing order. Limit each resource page to 1,000 rows.
Fetch each batch with POST and a CONSTRUCT query restricted by `VALUES ?s`.
Do not use OFFSET or order the CONSTRUCT query. NLM truncates the ordered
CONSTRUCT query at offset 10,000. Pack batches to at most 9,000 expected triples,
below NLM's 10,000-triple CONSTRUCT response limit. Reject individual resources
outside the supported range of 1 to 9,000 triples.
Require initial and final resource and triple counts. Require each response's
per-resource triple counts to match the SELECT results. Require downloaded totals
to match the initial totals and require final totals to remain unchanged.
Fail if any required count is unavailable. Keep only the current resource page
and RDF batch in memory. Publish the temporary output only after all checks pass.
Remove temporary output on failure or interruption. Preserve the confirmation
prompt and reuse existing output files without validation.
Keep tool implementations in `src/mtw/`. Share namespace replacement and translation
extraction with the existing modules. Only a new inactive download needs NLM access.

Before binding the app, validate the database through the factory and probe
the configured worker root and Fuseki `/$/ping` with the CLI health checks.
Use bounded retries. Release the instance lock and temporary configuration
on failure. Leave ongoing service supervision to the deployment environment.

Use `app` for the Flask GUI and `worker` for its separate processing service.

Use the same management services on native Windows, Linux, and in Docker.
Keep Docker build, lifecycle, remote contexts, and transport outside `mtw`.
Use Fuseki `/$/ping` for readiness. Do not add a replacement health protocol.

Use [Management CLI](../docs/cli.md) as the authoritative command, option,
environment-variable, and configuration reference.
Use explicit instance paths outside the source checkout.

### RDF storage and lifecycle

Resolve the server JAR as `FUSEKI_HOME/fuseki-server.jar`.
Use the instance `conf/mesh.ttl` as the default assembler. Package it and copy it
only when missing. Preserve explicit overrides and stable paths during annual updates.
Require `fuseki:name`, `tdb2:location`, and `text:directory` to match the effective
`SPARQL_DATASET`, `databases/<SPARQL_DATASET>`, and `indexes/<SPARQL_DATASET>`.
Reject mismatches before storage access without editing the assembler.
Dataset names start with an ASCII letter or digit and contain only ASCII letters,
digits, underscores, hyphens, and periods.
Generated assemblers must not replace the maintained assembler.

Resolve `FUSEKI_BASE` before storage paths. Default it to the original working directory.
Create it when needed. Use it as each Jena child's working directory and environment
value without changing the parent environment. Keep runtime and distribution separate.
Resolve input and output paths before starting children.
Bare `--mesh`, `--translations`, and RDF `--backup` filenames resolve under
`<MTW_DATA_DIR>/imports/rdf/`. Other relative RDF input paths resolve from
`<MTW_DATA_DIR>`. Preserve absolute paths and management database input rules.
Configured `MESH_FILE` is relative to the selected INI directory.
Keep assembler paths platform independent and native services on the same storage base.
Development UI mode uses an isolated `mtw-dev` runtime and an assembler with absolute
storage paths. Preserve service security files.

Use operating-system file locks for local storage on Windows and POSIX systems.
Hold RDF locks through loading, indexing, dumps, and the complete server lifetime.
Acquire RDF locks before instance locks when both are needed.
Stop all writers before offline maintenance. CLI app and worker processes hold
instance lifetime locks. Maintenance also exposes the existing `_lockdb.lock` flag.
Do not treat that flag as a replacement for stopping external writers.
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
versioned MeSH URI prefixes in the English RDF input.
Normalize them to `http://id.nlm.nih.gov/mesh/` in a temporary
gzip copy before loading. Share the streaming replacement implementation with
`mtw tools update-ns`. Preserve the original input and record its checksum.
Require a local MeSH input file and validate the normalized RDF.

Accept `.nt`, `.ttl`, `.nq`, and their gzip variants for all managed RDF inputs
and the RDF inputs of `update-ns`, `nt2trx`, and `extract-deleted`.
Use the shared `mtw.rdf_io` preparation step. Detect the serialization by the
case-insensitive suffix after removing `.gz`. Validate usable N-Triples with RIOT.
Normalize temporary filename suffixes when Jena cannot recognize their case.
Preserve the original source URI as the base for relative Turtle IRIs.
Use RIOT to convert Turtle to temporary gzip N-Triples. For N-Quads, use RIOT
to produce validated N-Quads, then flatten all statements through streaming RDFLib
storage. RIOT's N-Triples writer ignores named quads and must not perform this flattening.
Discard graph names for MTW processing and restore. Do not retain complete graphs
in memory. Retain originals and record original input filenames and checksums.
Restore must not normalize MeSH namespaces. Keep backup output formats unchanged.
Keep standalone tool output formats and naming unchanged. Resolve their Java/Jena
options from CLI arguments and environment without loading an instance INI.
Only RDF-input tools require Java/Jena. Keep TSV conversion and inactive downloads
independent of RIOT. Remove temporary conversions on success, failure, and interruption.
Publish transformed outputs only after processing succeeds.

For `rdf update --backup`, extract translation predicates from all input graphs in
`http://www.medvik.cz/schema/mesh/vocab/#`.
Use the same N-Triples splitter after shared RIOT preparation for every format.
Keep the splitter's internal interface restricted to N-Triples.
Filter actual predicates and replace actual IRI terms, including datatype IRIs,
without interpreting literal text as RDF structure.
Reject malformed inputs and backups without translation predicates.
Do not import previous English triples during translation extraction.
For `rdf update --backup`, also recover official inactive source data through the
shared `extract-deleted` implementation. Prepare the backup with RIOT once and
reuse the N-Triples for translation extraction and inactive recovery.
Select backup subjects with boolean `meshv:active false`. An optional
`--deleted FILE` adds the ENG descriptor and concept identifiers from
`deleted_mh.txt`. Require a full backup when this option is supplied.
Validate the report before creating the preparation marker. Reject report
identifiers absent from the backup. Do not infer deletions from missing subjects.
Follow only `meshv:preferredConcept`, `meshv:concept`, `meshv:preferredTerm`, and
`meshv:term` to recover required linked subjects. Keep selected identifiers in
memory and stream the RDF in successive passes. Do not load the complete graph.
Keep official MeSH and W3C predicates separate from translation predicates.
Retain the unversioned NLM namespace requirement for inactive backup extraction.
The new source owns official triples for subjects it contains. Omit backup
triples for those subjects. Reject an explicitly active current subject that
the backup or report identifies as inactive. Replace recovered seed subjects'
active values with one boolean false marker. Preserve linked subjects' status.
Require linked subjects to exist in the backup or the new source.
Apply the existing `[OBSOLETE] ` label rule only to matching report strings.
Keep existing obsolete labels unchanged when no report is supplied.
Validate nonempty recovery output before loading it with the source and
translations. Record recovery counts and original report checksums in `ready.json`.
Use `mesh_inactive_backup.nt` as the standalone extractor's default output.
Make its positional deletion report optional and preserve explicit `--out` paths.
Accept a prepared `mesh_complete.ttl.gz` through `--mesh` without a special flag.
This input already combines official MeSH and downloaded inactive records.
Do not call `get-inactive` during an update. Operators can prepare an equivalent
source from official MeSH and a reviewed `mesh_inactive.ttl` download.
Accept reviewed exports and splitter output through `--translations`.
Report missing English references in `missing-source.tsv`; preserve those translations.
Do not change management data during RDF updates. Review namespace changes separately.
Only explicit `update-year` changes the host INI and retains year history.

### CLI configuration and lifecycle

Resolve settings from explicit arguments, environment, selected INI, then defaults.
Keep credentials in the private INI. Native commands do not read `.env`.
Use `INSTANCE/conf/mtw.ini` by default for management, app, and worker commands.
Treat `mtw-dist.ini` as an installation template only.
Reject a missing selected INI before startup. Report its path and an
`mtw instance prepare` instruction.
Preparation copies missing defaults and assigns ownership. It preserves files
and does not initialize databases or create credentials.
Use a private temporary INI for overrides and remove it after completion.
Modify the selected INI only during explicit restore or `update-year`.
Support the same explicit INI overrides for Compose and native execution.

Invoke Java directly without a shell. Resolve it from `--java`, `MTW_JAVA`,
`[management] JAVA`, `JAVA_HOME`, then `PATH`. Do not fall back on execution failure.
Resolve JVM options from `--java-options`, `[management] JAVA_OPTIONS`, then empty.
An explicit CLI value replaces the INI value, including an empty value.
Use `shlex.split` without shell expansion. Apply options to all Jena Java calls.
Forward termination and wait for Java before releasing storage locks.
Remove partial output after interrupted streamed dumps.

### RDF storage validation

Require separate, non-nested triplestore and text index paths.
Keep the operation lock, preparation markers, and `missing-source.tsv` in the
selected triplestore directory. Use the same resolved storage for loading,
indexing, serving, and backups. Select one assembler file; do not expand wildcard paths.

Only RDF commands and full backups require an assembler. Instance initialization may
read one to check RDF generation metadata for cache invalidation.
Serve and backup accept existing `Data-NNNN` generations without `ready.json`.
Jena validation and locks still apply. Reject a `preparing` marker.
Serving requires Lucene segments. Never initialize missing storage during serve or backup
or add preparation metadata to unmarked storage.
For unmarked storage, backup records unknown RDF year and namespace; `ensure` cannot
assert a match. Keep native service control in PowerShell or the operating system
service manager. Use `mtw` directly for Docker service commands.

## Packaging

Use Python 3.12, Java 21, and matching Jena/Fuseki 5.6.0 in the Docker image.
Verify Jena archives against published SHA512 checksums during the build.

### Windows

Build one console executable with PyInstaller `--onefile`. Keep the two server processes separate.
Build `dist/mtw.exe` from `src/mtw/__main__.py`. Include the database migrations,
PostgreSQL runtime modules, and public preparation defaults under `mtw/defaults`.
Bundle only the public `mtw-dist.ini` template. During Windows instance preparation,
copy the template under its original name if missing. Never create or overwrite
`mtw.ini` during Windows preparation. Do not select the template as the active INI.
The operator must copy the template to `conf/mtw.ini` and edit the copy before startup.
Preserve an existing target configuration. Bundle only the public configuration
files listed by the build and the `resources/pyuca` and `resources/mtw` data. Exclude credentials,
databases, and runtime counters.
CLI application contexts set `MTW_INSTANCE_DIR` in the Flask configuration so
shared path resolution honors the selected instance in frozen executables.
Copy resources, templates, and static files. Copy these configuration resources
to `dist/instance/conf/`:

- `instance/conf/norm_chars_table.tsv.txt`
- `instance/conf/mtw-dist.ini`
- `instance/conf/mesh.ttl`
- All `instance/conf/mesh_tree_top_*.json` files

Require at least one `mesh_tree_top_*.json` source file. Stop the build if a required
source file is missing or a copy fails.

Use `instance/resources/mtw/structure.json` as the authoritative JSON export
structure example. Include `resources/mtw` in distribution resources and packaged
preparation defaults. During instance preparation, copy the selected instance's
`resources/mtw/structure.json` to `<MTW_DATA_DIR>/out/structure.json` when the destination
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
Complete-installation smoke tests remove their unique image tag after container
cleanup and retain the shared build cache.
