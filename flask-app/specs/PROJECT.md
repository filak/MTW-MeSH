# MTW-MeSH project constraints

This specification defines development and operations constraints.
Follow [AGENTS.md](../AGENTS.md) for change policy and quality checks.
Use [README.md](../README.md) for installation, migration, testing, and deployment.

## Purpose and translation languages

MTW-MeSH supports translation of English MeSH into these configurable target languages:

- Czech (`cze` → `cs`)
- French (`fre` → `fr`)
- German (`ger` → `de`)
- Italian (`ita` → `it`)
- Norwegian (`nor` → `no`)
- Portuguese (`por` → `pt`)
- Croatian (`scr` → `hr`)
- Spanish (`spa` → `es`)

Use `TARGET_LANG` to select the target language for each configuration.
Set `TARGET_LANG` to the two-letter code.
Use `src/shared/templates/target_language.html` to map this code to the English
language name in `src/shared/templates/prompt_trx.html`.
Use `SOURCE_NS` for source MeSH resources and `TARGET_NS` for target resources.
Keep translation processing, validation, views, and exports independent of a
specific target language. Use the configured target language for RDF language tags.
Keep the user interface language separate from the MeSH target language.
Treat Czech configuration values and legacy identifiers as compatibility cases,
not as requirements for other translations.

## Runtime and source layout

Use Python 3.12 for development and production.
Support Windows development and native Windows Server deployment.
Support Linux production deployment with Docker.
During initial development, run the web application and worker on the Windows host.
Keep the web application and worker as separate processes in both deployment environments.
Use the existing Flask application factories and Waitress production servers.

- `src/application/` contains the web factory, routes, login, database access,
  audit handling, and presentation code.
- `src/worker/` contains the worker factory, API endpoints, statistics processing,
  export processing, and worker version.
- `src/shared/` contains configuration loading, common file and text helpers,
  API authentication, logging setup, and SPARQL query execution.
- `src/` contains the existing development and production entry scripts.
- `src/tools/` contains the standalone tools. The Windows build places their
  executables in `dist/tools/`.

The worker and shared Python modules must not import `application`.
Shared Python modules must not import `worker`.
The web application must not import worker processing code.
Keep web-only functions in `application`.
Keep worker-only processing in `worker/services.py`.

## Docker installation and development RDF service

Use `compose.yaml` to run Fuseki in Linux containers on Docker Desktop or Linux
Docker Engine. Build the `mtw-mesh` image with matching Jena and Fuseki versions.
Keep the web application and worker on the host for initial development.
Keep the relational management database separate from Fuseki.
Use Docker Jena/Fuseki for host development. Keep development SQLite in the host
`instance/db` directory.

Use `compose.install.yaml` for the complete local Docker installation.
Build application and Fuseki images from the same configured remote Git context.
Allow a local context to test unpublished Docker changes.
Use separate web, worker, and Fuseki services with Python 3.12 and Waitress.
Use SQLite in a named volume. The worker does not open the relational database.
Do not add a separate SQL server service. Use configurable numeric runtime user
and group IDs. Use host bind mounts for instance files, read-only RDF inputs,
and portable backups. Overlay the live SQLite volume at `instance/db`.
Keep exports and temporary locks shared between the web and worker containers.

Allow development and complete Docker installation to use the same optional `.env`.
Maintain one shared environment template at the repository root: `.env.example`.
Keep only Docker build, storage, ports, and runtime identity settings in `.env`.
Require an explicit `prepare` step before a new complete installation.
Copy missing repository defaults from the application image into the host instance.
Preserve existing files. Always use `instance/conf/mtw.ini` in the complete installation.
Read RDF preparation year and source namespace from this INI.
Use its optional `[docker] MESH_FILE`, `MESH_URL`, and `MESH_SHA256` values for RDF inputs.
Validate configuration before loading RDF. Reject mismatched prepared RDF metadata.
Apply Docker networking, file paths, SQLite selection, and local HTTP security
settings to a temporary container configuration at each startup.
Keep CSRF protection enabled. Do not rewrite the selected host INI during startup.
Keep private settings in the mounted `conf/cred/mtw.secrets.ini` file.

Use host `instance/_data/imports/db` and `instance/_data/imports/rdf` for inputs.
Mount their parent at `/input` read-only in container tools.
Write standalone SQLite `.bak` files to `instance/_data/backups/db`.
Write full RDF dumps to `instance/_data/backups/rdf`.
Write matching portable backup sets to `instance/_data/backups/sets`.
Use these defaults in both Compose installations. Create these directories during preparation.
Mount the backup parent at `/backups`. Refuse existing backup destinations.

Run initialization as Compose dependencies before application startup.
Seed missing instance resources. Initialize only a new database. Validate existing
databases without migration. Retain configuration, administrator credentials,
session keys, worker keys, and the custom concept counter on restart.
Create an empty custom concept counter only for a new database when no counter exists.
Generate a private initial administrator password file. Do not print its value.
Wait for dependency readiness before starting application services.
Use loopback HTTP with `--relax` only for local evaluation. Preserve CSRF protection.
Keep worker token authentication enabled. Do not start the worker with `--relax`.
Refuse replacement database initialization when an existing instance loses its SQLite file.
Keep production requirements for secure cookies and a trusted HTTPS proxy unchanged.

Take a portable backup with writers and Fuseki stopped. Include an integrity-checked
SQLite copy, a full RDF dump, extracted default-graph translation triples, configuration,
resources, administrator keys, the counter, version metadata, and checksums.
Exclude sessions, caches, stale locks, and generated exports.
Publish completed backups into the host backup directory without overwriting existing sets.
Restore into unused storage. Verify checksums before restoring data.
Keep historical UTC migration explicit. Keep matching snapshots for rollback.
Invalidate derived application caches when the RDF generation changes.
Apply annual configuration changes only through an explicit operation.

Use explicit `clean`, `restore`, and `update` preparation operations.
Require a fresh named volume for each operation. Serialize preparation and serving
with an exclusive volume lock. Serve only completed preparations.
Reuse the Jena 5 MTW assembler with container-specific storage paths.
Build the text index after loading RDF. Preserve the existing search fields and analyzers.
Bind the published development endpoint to the host loopback address.
Enable the Fuseki administration UI in the development Compose service.
Use a separate Fuseki runtime directory for the development UI.
Allow anonymous UI access only in this local development mode.
Keep the complete installation's default server without the UI.

For annual updates, combine a new official English RDF dataset with the existing
translation triples. Retain the previous volume for rollback.
Keep the management database unchanged. Report missing source references without
deleting translation data. Review namespace changes separately.
Restore SQLite through the backup API into an unused filename and check integrity.
Use native backend procedures for MSSQL and PostgreSQL restores.
Do not initialize, migrate, or convert an existing database during RDF preparation.

## Processing boundary

The web application requests statistics and exports through the worker HTTP API.
The worker runs each operation in its request thread. There is no job queue.

Preserve the existing API paths, HTTP methods, authentication, and response bodies.
Preserve the entry script names, CLI options, default ports, and version values.

## Relational database

Use Flask-SQLAlchemy and SQLAlchemy models for web database access.
Keep the extension in `application/modules/extensions.py`.
Keep `User` and `Audit` in `application/modules/models.py`.
Keep the existing database service functions in `application/modules/database.py`.
Return plain dictionaries and lists to callers.
The worker does not initialize a relational database engine.

Select `sqlite` (default), `mssql`, or `postgres` with `[appconf] DATABASE_TYPE`.
Load credentials for the selected database backend only in the web process or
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

Normal web startup validates required tables and columns without applying DDL.
Require the existing SQLite file. Do not silently create an empty replacement.
Keep existing data, indexes, views, and unrelated triggers unchanged.
Use timezone-aware UTC datetime values for `User.created`, `User.updated`,
`Audit.created`, and `Audit.updated`. Require non-NULL timestamp values.
Use a SQLAlchemy UTC datetime type. Reject naive datetime inputs.
Normalize aware inputs to UTC. Store UTC without an offset in SQLite and restore
the UTC timezone when reading. Use `DATETIMEOFFSET` in MSSQL.
Use `TIMESTAMP WITH TIME ZONE` in PostgreSQL. Use `statement_timestamp()` for
database insert defaults. Convert timestamps to UTC before report month grouping,
independent of the PostgreSQL session timezone.
Use UTC database defaults. Replace SQLite local-time update triggers with UTC
triggers that preserve explicit timestamp updates.
Display database timestamps with a UTC label. Group reports by UTC calendar month.
Keep `targetyear` independent of the timestamp calendar year.

Keep audit snapshots and other large text values as text.
Use `NVARCHAR(max)` for large MSSQL text values.
Do not add foreign keys or cascading deletes to historical audit records.
Build report aggregates from the models instead of depending on database views.
Group resolved reports by `resolvedby`, event, state, month, and target year.
Preserve missing-user groups and historical audit records.

### Historical UTC migration

Use Alembic for the explicit historical local-time to UTC migration.
Read the historical source timezone from `[appconf] TIMEZONE` in each main INI.
Use an IANA name such as `Europe/Prague`. If absent or empty, use the local machine
timezone. On Windows, use `dateutil.tz.tzwinlocal()` and the local registry rules.
Use an explicit IANA timezone when historical rules differ from the local rules.
This setting does not change UTC storage or display.
Reject invalid names, NULL or malformed historical timestamps,
ambiguous local times, and nonexistent local times before changing the database.
Stop writers and verify a database backup before applying the migration.
For SQLite, the migration creates a unique `.pre-utc-*.bak` file beside the
database after preflight and before any changes. In Docker, use
`MTW_SQLITE_BACKUP_DIR=/backups/db` to write it directly to the host backup directory.
Use the SQLite backup API while
holding the write lock. Check the backup with `PRAGMA integrity_check`.
If backup creation or validation fails, stop without applying the migration.
Keep the backup if migration fails. Do not create backups during validation-only
runs or when the database already has the UTC revision.
Do not create automatic backups for other database backends.
Support optional SQLite compaction with `--upgrade --vacuum`. Run `VACUUM` after
the migration commits, outside a transaction. Allow this operation on databases
already at the UTC revision. Reject `--vacuum` without `--upgrade` and for other
backends. If compaction fails, report that the migration remains committed.
Preserve all other row values, including password hashes and audit snapshots.
Record the UTC revision in `alembic_version`. Reject unmigrated databases at normal
startup. Never stamp an existing local-time database as UTC without conversion.
Do not automatically downgrade UTC timestamps. Restore the backup for rollback.
Test the migration on a restored copy before production use.

### Initialization

Use `python src/init-database.py --config conf/mtw.ini` to initialize a new database.
Refuse existing SQLite files and databases that contain tables.
The SQL Server or PostgreSQL database must already exist and be empty.
New database initialization creates the UTC schema and records its revision.
Use the UTC SQLite schema script for new SQLite databases.
Use model metadata and bounded indexes for new MSSQL and PostgreSQL databases.
Create server tables, indexes, and the UTC revision in one transaction.
PostgreSQL support starts with new UTC databases. The historical local-time
migration supports only SQLite and MSSQL. Data transfer to PostgreSQL requires
a separate reviewed procedure that preserves identifiers and resets ID sequences.
Do not migrate an existing database during initialization.
Changing the backend selects a different database. It does not transfer data.

## Private configuration and worker authentication

Read private settings from `instance/conf/cred/mtw.secrets.ini`.
Do not load credentials from the main INI file.
Parse private values literally, including percent signs.
For frozen applications, resolve the private file beside the executable in `instance/`.

Use `[worker] API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD` for optional worker basic authentication.
Both processes load these worker credentials.
If both values are absent or empty, disable basic authentication.
If only one value is present, reject the configuration.
Keep worker token authentication unchanged.

## Shared resources

Use the custom `FileSystemCacheMsgspec` backend for Flask-Caching in the web
application. Store MessagePack cache files in `instance/cache/` with `msgspec`.
Use `mmh3` for cache filenames. Compression is disabled by default.
Keep the Flask-Session cachelib backend and session directory separate.
Do not reuse cache entries from the previous backend. Regenerate values on cache misses.

Keep web templates in `src/application/templates/`.
Keep SPARQL templates in `src/shared/templates/sparql/`.
Both application factories register the shared template loader.
Preserve template names such as `sparql/stats/descriptor.sparql`.
For frozen executables, load templates from `templates/` beside the executable.
The Windows build copies both source template directories to this directory.
Keep static resources in their existing locations.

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

## Concept proposal rejection

When a `set_notrx` proposal is rejected, clear the not-translatable flag and
restore the previous target-language terms from the audit snapshot in one SPARQL
batch. Restore their saved identifiers, relationships, and metadata. Resolve the
audit only after the batch succeeds. If the batch fails or the term snapshot is
missing, keep the proposal unresolved so the operation can be retried.

Apply the same ordering to every supported automatic rollback. This includes
rejected concept insertions and deletions, scope note deletions, and source note
insertions, updates, and deletions. Use the event stored in the audit record to
select the rollback. If a rollback fails or its required snapshot is missing,
do not change the audit status, resolver, or review comment.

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
Use in-process rate limit storage for the single web server process.
Rate limit counters reset when the process restarts.
Before adding web server processes, configure a shared rate limit backend.
Allow access to the web server only through the trusted reverse proxy in production.
The proxy must replace forwarded client address and scheme headers.

Production startup rejects disabled CSRF protection and insecure session or CSRF cookies.
Development settings require debug mode or the explicit `--relax` option.
Use POST with a CSRF token to allocate a custom concept identifier.

Revalidate each database account before each protected request.
Invalidate the session if the account is removed, disabled, or locked.
Invalidate the session if the username, password hash, or role changes.
Revalidate the configured administrator credentials in the same way.
Sessions created before this validation was introduced require a new login.

Allow descriptor lock changes for contributors, editors, managers, and administrators.
Allow managers and administrators to override another user's descriptor lock.
Block descriptor lock changes while the database maintenance lock exists.
Descriptor locks are advisory flags that show who is working on a translation.
The server does not reject concept or note edits, proposals, or proposal resolution
because another user owns the descriptor flag. The edit modals retain ownership
conditions on proposal and save controls. They also hide and disable an editor's
concept deletion control when another user owns the flag.
Keep the flag visible and retain the ownership rules for changing the flag itself.
Reject concept and note edits, custom concept identifier allocation, and audit
approval or rejection while the database maintenance lock exists. Check this lock
on the server before changing RDF or audit status. Do not rely on hidden controls
in the user interface to enforce the database maintenance lock.

Serialize custom concept identifier allocation with exclusive creation of
`_cpid.lock` in the configured temporary directory. Keep the lock through the
counter read, SPARQL lookup, SPARQL update, and counter write. Return HTTP 409
if another allocation holds the lock. Release the lock when an operation raises
an exception. After an abrupt process termination, check for a stale lock
before allocating another identifier.

Acquire worker processing locks with exclusive file creation.
Keep the lock until statistics processing and export conversion finish.
Release the lock when an operation raises an exception.
After an abrupt process termination, check for a stale lock before restarting processing.

Write operational logs to the console in all modes.
In debug mode, also write a separate debug log file.
Include timestamps, severity, process names, component names, client addresses,
and correlation identifiers when available.
Do not log request headers or request environments.

Validate SPARQL structural inputs before sending a query or update.
Allow source MeSH identifiers in `SOURCE_NS`.
Allow custom UUIDs in the configured `TARGET_NS` for each target language.
Retain support for legacy Czech identifiers in `TARGET_NS` for compatibility.
Legacy Czech identifiers use `cze` followed by seven ASCII digits, such as
`cze0074248`. Preserve existing identifier values during updates.
Do not require the `cze` identifier format for other translations.
Allow only the supported predicate names, relationships, operations, languages,
and object types. Reject invalid structural inputs with HTTP 400.
Use the shared SPARQL Jinja filters to serialize complete RDF literals and resources.
Do not add quotation marks around serialized terms.
Keep text normalization separate from RDF serialization. Encode each value once.
Do not insert request values into SPARQL comments.
Preserve Lucene search syntax inside the serialized SPARQL search literal.

## Verification

Use focused tests under `tests/unit/` for the affected component.
Use `tests/unit/worker/` to verify the source boundary, worker factory,
authentication, endpoint dispatch, resource paths, and outputs.
Block external service calls in unit tests.
Follow the verification sequence in [AGENTS.md](../AGENTS.md#verification).
Run each verification command separately.
Verify Windows packages separately before production deployment.

### Templates

Use djLint only for HTML Jinja templates in `src/application/templates`.
For each changed HTML Jinja template, lint and safely repair errors:

```powershell
python -m djlint <template_path> --profile=jinja --lint
```

Then format the template:

```powershell
python -m djlint <template_path> --profile=jinja --reformat
```

Exclude `.sparql` files from djLint. HTML formatting can change namespace IRIs.
If a SPARQL template changes, run the Jinja compilation and SPARQL parser tests:

```powershell
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```
