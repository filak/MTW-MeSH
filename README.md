# MTW-MeSH
Medical Subject Headings Translation Workflow

The MTW-MeSH Flask application supports translation of English MeSH into configured target language.

Please see the [Wiki](https://github.com/filak/MTW-MeSH/wiki) for the details of this project.

[![CodeQL](https://github.com/filak/MTW-MeSH/actions/workflows/codeql-analysis.yml/badge.svg)](https://github.com/filak/MTW-MeSH/actions/workflows/codeql-analysis.yml)

Codacy status

[![Codacy Badge](https://app.codacy.com/project/badge/Grade/082dd274dda849d090a5f2abe8dc9fed)](https://app.codacy.com/gh/filak/MTW-MeSH/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)

> This project uses LLM assisted programming tools.

## Development

Use Python 3.12, Git, and Docker Compose v2. Start Docker first.
Use Docker Desktop with Linux containers on Windows, or Docker Engine on Linux.
This setup imports the English-only MeSH RDF dataset into Docker Fuseki and runs MTW app and MTW worker on the host.
For a complete container installation, use [Complete Docker installation](docs/docker.md#complete-installation).
For existing data, use the [Docker restore or update procedures](docs/docker-development.md).
Do not initialize a management database restored from backup.

1. Clone the repository and create the virtual environment:

   Windows:

   ```powershell
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   python -m pip install -e .
   ```

   Linux:

   ```bash
   git clone https://github.com/filak/MTW-MeSH
   cd MTW-MeSH
   python3.12 -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r requirements_dev.txt --upgrade
   python -m pip install -e .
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
   For multiple checkouts, set a unique `COMPOSE_PROJECT_NAME` and host port in each `.env`.
   Follow [Compose project isolation](docs/docker.md#compose-project-isolation).

   On Linux, run `id -u` and `id -g`.
   Set `MTW_UID` and `MTW_GID` in `.env` to these numeric values before running Compose.
   Create the host SQLite directory with `mkdir -p instance/db`.
   If `MTW_MANAGEMENT_DIR` is set, create that directory instead.
   Ensure that your host user can write to this directory.

3. Prepare the instance before configuring it or downloading RDF:

   ```text
   mtw instance prepare --instance-dir instance
   ```

   Edit `instance/conf/mtw.ini` before loading RDF.
   Set `[appconf] TARGET_YEAR` to the year of your input dataset.
   Set `PREV_YEAR_DEF` to the previous MeSH version used for comparison.
   For the 2026 dataset in this example, use:

   ```ini
   [appconf]
   TARGET_YEAR = 2026
   PREV_YEAR_DEF = 2025
   ```

   Download the [official English MeSH RDF for 2026](https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/2026/mesh2026.nt.gz) as gzip-compressed N-Triples.
   Put `mesh2026.nt.gz` in `instance/_data/imports/rdf/`.
   The CLI also accepts Turtle (`.ttl.gz`). See [RDF input formats](docs/cli.md#rdf-input-formats).
   If `MTW_INPUT_DIR` is set in `.env`, use its `rdf/` subdirectory instead.
   Run:

   ```
   docker compose build
   docker compose run --rm --no-deps mtw rdf clean --year 2026 --mesh /input/rdf/mesh2026.nt.gz
   docker compose up -d --wait fuseki
   ```

   Match the year and filename to your input. `clean` requires an empty volume.
   If preparation fails, follow the [Docker retry procedure](docs/docker.md#retry-a-failed-rdf-preparation)
   before you run `clean` again.
   It loads English RDF and builds the search index without translation triples.
   Normal startup does not reload data.

4. Validate the dataset with a small SPARQL query.
   Set `fusekiPort` or `fuseki_port` below to `MTW_FUSEKI_PORT` from `.env`.
   If unset, use `3030`.

   Windows:

   ```powershell
   $fusekiPort = 3030
   Invoke-RestMethod -Uri "http://127.0.0.1:$fusekiPort/mesh/query" -Method Post -Body @{ query = 'ASK { ?s ?p ?o }' } -Headers @{ Accept = 'application/sparql-results+json' } -TimeoutSec 30
   ```

   Linux:

   ```bash
   fuseki_port=3030
   curl --fail --max-time 30 -H 'Accept: application/sparql-results+json' --data-urlencode 'query=ASK { ?s ?p ?o }' "http://127.0.0.1:${fuseki_port}/mesh/query"
   ```

   Expect `boolean` to be `true`.
   Open `http://127.0.0.1:<port>/` for the Fuseki GUI. Use the same port.

5. Check the [required instance resources](docs/cli.md#required-instance-resources).
   In `instance/conf/mtw.ini`, set the host connection for both the MTW app and worker:

   ```ini
   [sparqlconf]
   SPARQL_HOST = http://127.0.0.1:3030/
   SPARQL_DATASET = mesh
   ```

   Replace `3030` with `MTW_FUSEKI_PORT` from `.env` if set. Keep the trailing slash.
   The host processes do not read this port from `.env`.
   If `SPARQL_HOST` is omitted, they use port `3030`, which can reach another Fuseki service.
   See [host connection settings](docs/docker-development.md#start-and-validate) for a custom-port example.
   The supplied INI leaves `[worker] API_STATUS` unset, so the worker API uses `public` mode.
   Local development does not require worker credentials in `instance/conf/cred/mtw.secrets.ini`.
   Keep this setup on loopback. For private mode, see [worker authentication](docs/cli.md#worker-authentication).
   For a new installation, initialize the configured database:

   ```
   mtw database init
   ```

6. Create the administrator configuration. Replace `YOUR_ADMIN_LOGIN` with your administrator username:

   ```
   mtw instance set-admin --login YOUR_ADMIN_LOGIN
   ```

   Enter the password at the hidden prompt. For automation, use `--password-file FILE`.
   Keep the generated `instance/conf/mtw-admin.tmp` private.
   Rerunning this command resets credentials and authentication keys.

7. Start the MTW worker and MTW app application in separate terminals.
   For restored data, use a database with the current schema version.
   Follow [legacy migration](docs/windows-legacy-upgrade.md) for pre-1.8.0 data.
   Activate the virtual environment in each terminal and run:

   ```
   python src/run-worker-dev.py
   ```

   ```
   python src/run-server-dev.py
   ```

   Open <http://127.0.0.1:5900>

   Check login, browsing, and English search.
   For a new English-only dataset, check translated search after creating and approving translations.
   For restored translation data, check translated search before enabling writes.

Stop Fuseki with `docker compose down`.

## Management CLI

Install the repository with `python -m pip install .`. Use `python -m pip install -e .` for development.
Use the same `mtw` commands on Windows, Linux, and inside Docker.
See [Management CLI](docs/cli.md) for configuration, migrations, backup, and remote Docker operations.

## Database configuration

SQLite is the default backend (`instance/db/mtw.db`). MSSQL and PostgreSQL are also supported.
See [Database setup and migration](docs/database.md) for connection settings,
worker authentication, and the required UTC migration for existing databases on version **1.8+**.

## Run tests and formatting checks

Install the development dependencies and activate the virtual environment.
Run each command separately:

| Check | Command |
| --- | --- |
| Unit tests | `python -m pytest tests/unit -q` |
| MTW worker unit tests | `python -m pytest tests/unit/worker -q` |
| Python formatting | `python -m black --check src tests` |
| Python lint | `python -m flake8 src tests` |
| HTML Jinja lint | `python -m djlint src --profile=jinja --lint` |
| HTML Jinja reformat | `python -m djlint src --profile=jinja --reformat` |
| JavaScript formatting | `python format_javascript.py --check` |

For a focused test, select the affected module under `tests/unit/`.
Unit tests block external service calls. MTW worker tests require no live configuration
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

## Build Windows packages

Install the development dependencies. Run from the repository root:

```powershell
.\!!build__dist_pyinstaller.bat
```

The script uses the active virtual environment. If none is active, it uses
`.venv`, then `venv`. Install `requirements_dev.txt` in that environment.
If a build fails, check the displayed error and `!build_dist_pyinstaller.rep`.

Use `dist/` as a build output directory. The script replaces static files and
templates there. Do not build into a live deployment. It packages the app, worker,
database and administrator commands, `dist/mtw.exe`, and standalone tools in `dist/tools/`.
It copies shared templates, required resources, and public distribution settings.
The management CLI includes public preparation defaults and database migrations.
Run `dist\mtw.exe --help` and test `instance prepare` with an unused instance directory.
Verify the package before following [Windows deployment](docs/windows.md).

## Deploy the application with Docker

Follow [Docker installation and operations](docs/docker.md).

## Windows deployment

Follow [Install and run MTW on Windows](docs/windows.md).

## Operator guides and workflows

- [Legacy data migration and configuration checklist](docs/legacy-data-migration.md)
- [Legacy Windows upgrade and annual update handoff](docs/windows-legacy-upgrade.md)
- [Legacy Docker upgrade](docs/docker-legacy-upgrade.md)
- [Project concepts and editorial workflows](https://github.com/filak/MTW-MeSH/wiki)
- [Native RDF preparation, restore, and annual update](docs/rdf.md)
- [Maintenance, backup, upgrades, and recovery](docs/operations.md)
- [HTTPS reverse proxy](docs/reverse-proxy.md)
- [Standalone RDF tools](src/tools/README.md)
- [SPARQL examples](docs/sparql/README.md)
