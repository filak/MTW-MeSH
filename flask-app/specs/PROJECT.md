# MTW-MeSH project constraints

## Purpose and translation languages

MTW-MeSH supports translation of English MeSH into different target languages.
Target languages include Czech (`cs`), French (`fr`), and German (`de`).
The project is not limited to these languages.

Use `TARGET_LANG` to select the target language for each configuration.
Use `SOURCE_NS` for source MeSH resources and `TARGET_NS` for target resources.
Keep translation processing, validation, views, and exports independent of a
specific target language. Use the configured target language for RDF language tags.
Keep the user interface language separate from the MeSH target language.
Treat Czech configuration values and legacy identifiers as compatibility cases,
not as requirements for other translations.

## Runtime and source layout

Use Python 3.12 for development and production.
Run the web application and worker as separate processes on the Windows host.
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

## Processing boundary

The web application requests statistics and exports through the worker HTTP API.
The worker performs processing in its own process.
An API request runs the selected operation in the worker request thread.
This design does not introduce a job queue.

Preserve the existing API paths, HTTP methods, authentication, and response bodies.
Preserve the entry script names, CLI options, default ports, and version values.

## Shared resources

Use the custom `FileSystemCacheMsgspec` backend for Flask-Caching in the web
application. Store MessagePack cache files in `instance/cache/` with `msgspec`.
Use `mmh3` for cache filenames. Compression is disabled by default.
Keep the Flask-Session cachelib backend and session directory separate.
Existing application cache entries are not reused. Regenerate values on cache misses.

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
Include the English descriptor annotation.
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
Both processes use the same configured export and temporary directories.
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
Use djLint only for HTML Jinja templates. Exclude `.sparql` files from djLint.
HTML formatting can change namespace IRIs. Verify Jinja compilation and rendered SPARQL syntax with
the focused parser tests.

## Verification

Use isolated tests in `tests/unit/worker/` to verify the source boundary,
worker factory, authentication, endpoint dispatch, resource paths, and outputs.
Block external service calls in unit tests.
Run Black, Flake8, and the focused pytest tests as separate commands.
Verify Windows packages separately before production deployment.

## Verify templates

Use djLint only for HTML Jinja templates in `src/application/templates`.
If an HTML Jinja template changes, run these commands for the changed file:

```powershell
python -m djlint <template_path> --profile=jinja --lint
```

Repair lint errors before you format the template:

```powershell
python -m djlint <template_path> --profile=jinja --reformat
```

Exclude `.sparql` files from djLint. HTML formatting can change namespace IRIs.
If a SPARQL template changes, run the Jinja compilation and SPARQL parser tests:

```powershell
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```
