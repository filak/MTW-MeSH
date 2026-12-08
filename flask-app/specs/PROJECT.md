# MTW-MeSH project constraints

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

Keep configuration and runtime data in the project-root `instance/` directory.
For frozen executables, use `instance/` beside the executable.
Both processes use the same configured export and temporary directories.
Preserve output filenames, compression formats, refresh intervals, and file locks.

## Security and operations

Use `Flask-Limiter==4.1.1` for request limits.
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
Revalidate descriptor locks before concept and note edits. Reject edits while
the database maintenance lock exists. If another user owns the descriptor lock,
reject the edit. Managers and administrators must first override that lock
through the descriptor lock controls.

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
Allow custom UUIDs and legacy Czech identifiers in `TARGET_NS`.
Legacy Czech identifiers use `cze` followed by seven ASCII digits, such as
`cze0074248`. Preserve existing identifier values during updates.
Allow only the supported predicate names, relationships, operations, languages,
and object types. Reject invalid structural inputs with HTTP 400.
Use the shared SPARQL Jinja filters to serialize complete RDF literals and resources.
Do not add quotation marks around serialized terms.
Keep text normalization separate from RDF serialization. Encode each value once.
Do not insert request values into SPARQL comments.
Preserve Lucene search syntax inside the serialized SPARQL search literal.
Use djLint only for HTML Jinja templates. Exclude `.sparql` files from djLint.
HTML formatting can change namespace IRIs. Do not add djLint suppression directives
to SPARQL templates. Verify Jinja compilation and rendered SPARQL syntax with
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
Do not add djLint suppression directives to SPARQL templates.
If a SPARQL template changes, run the Jinja compilation and SPARQL parser tests:

```powershell
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```
