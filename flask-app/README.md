# MTW-MeSH web application

MTW-MeSH supports translation of English MeSH into configured target languages.
See [specs/PROJECT.md](specs/PROJECT.md) for development and operations constraints.

> This project uses LLM assisted programming tools.

## Development

Use Python 3.12, Git, and Docker Compose v2. Start Docker first.
Use Docker Desktop with Linux containers on Windows, or Docker Engine on Linux.
This setup creates English-only RDF in Docker and runs web and worker on the host.
For a complete container installation, use [Complete Docker installation](#complete-docker-installation).
For existing data, use the [Docker restore or update procedures](#docker-fuseki-for-development).
Do not initialize a management database restored from backup.

1. Clone the repository and create the virtual environment:

   Windows:

   ```powershell
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH\flask-app
   py -3.12 -m venv venv
   .\venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   ```

   Linux:

   ```bash
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH/flask-app
   python3.12 -m venv venv
   source venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   ```

   For runtime dependencies only, use `requirements_mtw.txt`.

2. If `.env` does not exist, copy `.env.example` to `.env`.

   Windows:

   ```powershell
   Copy-Item .env.example .env
   ```

   Linux:

   ```bash
   cp .env.example .env
   ```

   Set `MTW_DATA_VOLUME` to an unused volume name, such as `mtw-mesh-dev`.
   Preserve existing settings and data volumes.

3. Download the official English MeSH RDF as N-Triples, gzip compressed.
   Put `mesh2026.nt.gz` in `instance/_data/imports/rdf/`.
   If `MTW_INPUT_DIR` is set in `.env`, use its `rdf/` subdirectory instead.
   Run each command below from `flask-app/`:

   ```
   docker compose build
   docker compose run --rm tools clean --year 2026 --mesh /input/rdf/mesh2026.nt.gz
   docker compose up -d --wait fuseki
   ```

   Match the year and filename to your input. `clean` requires an empty volume.
   It loads English RDF and builds the search index without translation triples.
   Normal startup does not reload data.

4. Validate the dataset with a small SPARQL query.

   Windows:

   ```powershell
   Invoke-RestMethod -Uri 'http://127.0.0.1:3030/mesh/query' -Method Post -Body @{ query = 'ASK { ?s ?p ?o }' } -Headers @{ Accept = 'application/sparql-results+json' } -TimeoutSec 30
   ```

   Linux:

   ```bash
   curl --fail --max-time 30 -H 'Accept: application/sparql-results+json' --data-urlencode 'query=ASK { ?s ?p ?o }' http://127.0.0.1:3030/mesh/query
   ```

   Expect `boolean` to be `true`. Open <http://127.0.0.1:3030/> for the Fuseki GUI.

5. For a new installation, initialize the configured database:

   ```
   python src/init-database.py --config conf/mtw.ini
   ```

6. Create the administrator configuration. Replace both placeholder values:

   ```
   python src/set-mtw-admin.py --login 'admin' --pwd 'test'
   ```

   Keep the generated `instance/conf/mtw-admin.tmp` private.
   Rerunning this command resets credentials and authentication keys.

7. Start the worker and web application in separate terminals.
   Activate the virtual environment in each terminal. Run from `flask-app/`:

   ```
   python src/run-worker-dev.py
   ```

   ```
   python src/run-server-dev.py
   ```

   Open <http://127.0.0.1:5900>

   Check login, browsing, and English search. Check translated search after loading RDF.

Stop Fuseki with `docker compose down`.

## Database configuration

SQLite is the default backend (`instance/db/mtw.db`). MSSQL and PostgreSQL are also supported.
See [Database setup and migration](docs/database.md) for connection settings,
worker authentication, and the required UTC migration for existing databases on version **1.8+**.

## Run tests and formatting checks

Install the development dependencies and activate the virtual environment.
Run each command separately from `flask-app/`:

| Check | Command |
| --- | --- |
| Unit tests | `python -m pytest tests/unit -q` |
| Worker unit tests | `python -m pytest tests/unit/worker -q` |
| Python formatting | `python -m black --check src tests` |
| Python lint | `python -m flake8 src tests` |
| HTML Jinja lint | `python -m djlint src --profile=jinja --lint` |
| HTML Jinja reformat | `python -m djlint src --profile=jinja --reformat` |
| JavaScript formatting | `python format_javascript.py --check` |

For a focused test, select the affected module under `tests/unit/`.
Unit tests block external service calls. Worker tests require no live configuration
or database. Security tests use a temporary SQLite database.

The JavaScript regression wrappers require `node` on `PATH`.
If `node` is unavailable, run the JavaScript scenarios with an available local
Node harness. Report those results separately from the Python test results.

To apply JavaScript formatting, run `python format_javascript.py`.
After repairing HTML lint errors, format each changed template with
`python -m djlint <template_path> --profile=jinja --reformat`.

Do not run djLint on `.sparql` files. After changing a SPARQL template, run:

```
python -m pytest tests/unit/shared/test_sparql_inputs.py tests/unit/worker/test_layout.py -q
```

## Complete Docker installation

Run web, worker, and Fuseki in separate Linux containers with SQLite.
Only Docker Compose v2 is required on the host. This setup uses local HTTP for evaluation.
Follow [Complete Docker installation](docs/docker.md#complete-docker-installation)
for configuration, startup, backup, restore, and annual updates.

## Docker Fuseki for development

Run only Fuseki in Docker while web and worker run on the host.
Use [Development](#development) for a new dataset.
See [Docker Fuseki operations](docs/docker.md#docker-fuseki-for-development)
for storage settings, restore, annual updates, backups, and Docker smoke tests.

## Deploy the application on Linux with Docker

Follow the [Docker deployment guide](https://github.com/filak/MTW-MeSH/wiki#docker)
and [Flask deployment documentation](https://flask.palletsprojects.com/en/stable/deploying/#deployment).
Run web and worker separately. The local Docker setups above are for development
and evaluation only.

## Build and deploy on Windows

Install the development dependencies. Run the build from `flask-app/`:

```powershell
.\!!build__dist_pyinstaller.bat
```

The build writes executables to `dist/` and standalone tools to `dist/tools/`.
It copies resources, templates, and static files.
It does not copy local databases, configuration files, or secrets.

Prepare `dist/instance/conf/mtw-dist.ini` from `instance/conf/mtw-dist.ini`.
Copy `instance/conf/norm_chars_table.tsv.txt` to `dist/instance/conf/`.
Copy `instance/conf/mesh_tree_top_<language>.json` to the same directory.
Replace `<language>` with the configured `TARGET_LANG`, such as `cs` or `fr`.
These configuration resources are required and are not copied by the build.
Provision private configuration and the database under `dist/instance/`.

For a new installation, run `init-database.exe --config conf/mtw-dist.ini`
and `set-mtw-admin.exe` with the arguments shown above from `dist/`.
For an existing database, use `migrate-database.exe` with the selected production INI.

Run `mtw-worker.exe` and `mtw-server.exe` from `dist/` in separate processes.
Both use `conf/mtw-dist.ini` by default, relative to `instance/`.
The default worker address is `http://127.0.0.1:5903/`.
The default web address is `http://127.0.0.1:5900/mtw/`.
Keep `WORKER_HOST` consistent with the worker port.

In production, enable CSRF protection and secure session and CSRF cookies.
Allow web access only through a trusted reverse proxy that replaces forwarded
client address and scheme headers. Verify Windows packages before deployment.
See the [Windows service installation guide](https://github.com/filak/MTW-MeSH/wiki/Installation-on-Windows).
