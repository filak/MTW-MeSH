# Docker installation and operations

Use Docker Desktop with Linux containers on Windows, or Docker Engine with Compose v2.
The complete installation needs no host Python, Java, or Jena.
It runs the MTW app, worker, and Fuseki separately with local HTTP access.
For production, use a trusted HTTPS proxy and secure cookies.
Follow [HTTPS reverse proxy](reverse-proxy.md) for production settings and checks.
For dataset choices, see [Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
See [Management CLI](cli.md) for command options and remote Docker operations.
See [Docker Compose](https://docs.docker.com/compose/) for Docker usage.
For Fuseki with the MTW app and worker on the host, see [Host development](docker-development.md).
For the old MTW 1.7.7 Docker setup, see the
[Legacy Docker upgrade checklist](docker-legacy-upgrade.md).

## Complete installation

### 1. Download and build

The default `MTW_VERSION` is `1.8.0`. To override it, select a published tag or full
commit. Use the same revision
for Compose and the source build. Download into an empty directory.
Set the selected revision before running these commands:

```powershell
$env:MTW_VERSION = "1.8.0"
Invoke-WebRequest "https://raw.githubusercontent.com/filak/MTW-MeSH/$env:MTW_VERSION/compose.install.yaml" -OutFile compose.install.yaml
```

On Linux:

```bash
export MTW_VERSION=1.8.0
curl -fL "https://raw.githubusercontent.com/filak/MTW-MeSH/${MTW_VERSION}/compose.install.yaml" -o compose.install.yaml
```

Run all commands from the Compose directory. The optional `.env` uses the shared
[`.env.example`](../.env.example). Keep an existing `.env`.
Use it for Docker paths, ports, volumes, runtime IDs, and build source only.
Save an overridden `MTW_VERSION` in `.env` for subsequent commands.
An absent or empty value uses this default.
Do not use a moving branch.
Remove an existing `MTW_SOURCE_CONTEXT` override to use the selected revision.
After changing the version, run the build command before starting containers.
On Linux, set `MTW_UID` and `MTW_GID` to the host owner's numeric IDs before preparation.

```text
docker compose -f compose.install.yaml build
docker compose -f compose.install.yaml run --rm app-prepare
```

### 2. Configure

Edit `instance/conf/mtw.ini`. Match the year, language, and namespaces to the RDF.
See [configuration file roles and selection](cli.md#select-configuration).
Check the [required instance resources](cli.md#required-instance-resources).
For local input, put the file in `instance/_data/imports/rdf/` and set:

```ini
[rdf]
MESH_FILE = /input/rdf/mesh2027.nt.gz
```

Use the actual filename. To download instead, leave `MESH_FILE` empty and set
`MESH_URL`. Its default is `https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/mesh.nt.gz`.
Verify that the download matches `TARGET_YEAR`. Set `MESH_SHA256` for optional verification.
Keep private values in `instance/conf/cred/mtw.secrets.ini`.

Restart the MTW app and worker after configuration edits.
Find exports in `instance/_data/out/`. Move old exports manually if needed.

### 3. Start and log in

```text
docker compose -f compose.install.yaml up -d --wait --wait-timeout 1800
```

The first RDF load can exceed 30 minutes. After a timeout, check:

```text
docker compose -f compose.install.yaml logs rdf-init app-init
```

Open <http://127.0.0.1:5900/mtw/>. Select administrator login with username `admin`.
Read the password from `instance/conf/cred/docker-initial-admin-password.txt`.
Keep this file private.

Set `MTW_APP_PREFIX=mesh` in `.env` for `/mesh/`, or `/` for the site root.
If you override the command with `app --relax --prefix mesh`, also set `MTW_APP_PREFIX=mesh`
for the health check.
Fuseki uses <http://127.0.0.1:3030/mesh/> without a GUI. The worker stays internal.

## Storage and preparation rules

Containers use `FUSEKI_BASE=/data`. The default assembler uses
`databases/mesh` for the triplestore and `indexes/mesh` for its text index.
The Fuseki service and management commands read the same host
`instance/conf/mesh.ttl`. Configure different storage paths in that file.
For volumes from the previous generated storage layout, restore a matching backup
into a fresh volume before switching to this layout. Keep the old volume for recovery.
The CLI refuses to initialize a different triplestore beside legacy preparation metadata.

Both Compose installations use these defaults:

| Setting or path | Use |
| --- | --- |
| `instance/` | Configuration and runtime files |
| `instance/_data/imports/` | Database inputs in `db/`; RDF inputs in `rdf/` |
| `instance/_data/backups/` | SQLite in `db/`; RDF in `rdf/`; full sets in `sets/` |
| `MTW_SQLITE_VOLUME` | Live SQLite |
| `MTW_DATA_VOLUME` | Live RDF |

Import and backup defaults follow `MTW_INSTANCE_DIR`. Override them with
`MTW_INPUT_DIR` and `MTW_BACKUP_DIR`. Use forward slashes in Windows paths.
Existing `.env` overrides remain active; change old paths explicitly.
Host database files are not imported automatically.
Stop the host MTW app and worker before sharing their instance with the complete installation.
Stop development Fuseki if it shares a volume or port.

Use a fresh volume for each RDF preparation, including retries after failure.
Never delete a volume during an operation.
Use `down` without `--volumes` for normal shutdown.

For `clean` or `update`, use `--url` instead of `--mesh` for an HTTPS download
without URL credentials. Add `--mesh-sha256 EXPECTED_SHA256` to verify the input.

## Back up and restore the complete installation

### Back up

Stop writers and Fuseki. Use an unused backup name:

```text
docker compose -f compose.install.yaml stop app worker fuseki
docker compose -f compose.install.yaml run --rm --no-deps mtw backup --name before-update
docker compose -f compose.install.yaml up -d --wait
```

Keep `instance/_data/backups/sets/before-update/` private.
Use the full set for recovery.

For separate files, stop the same processes and run:

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw instance backup-sqlite --name before-update.bak
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf backup --name before-update.nq.gz
```

Find the files in `instance/_data/backups/db/` and `instance/_data/backups/rdf/`.
Keep configuration and keys separately when using these files for recovery.

### Restore

Restore accepts Jena RDF formats, including compressed N-Triples and N-Quads.
Use N-Quads to retain named graphs. Export raw TDB directories with compatible Jena tools first.
Use unused destinations. For historical databases, follow
[UTC migration](database.md#utc-database-migration).

For MSSQL or PostgreSQL, omit both management options. Restore with native backend tools
into a separate database, then select it in the main INI and private configuration.
Changing the backend does not transfer data.

Select unused `MTW_INSTANCE_DIR`, `MTW_SQLITE_VOLUME`, and `MTW_DATA_VOLUME`.
Keep previous storage for rollback. Set `MTW_BACKUP_DIR` to the existing backup parent.
Do not prepare the instance before restore.

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw instance restore --bundle /backups/sets/before-update
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /backups/sets/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml run --rm app-prepare
docker compose -f compose.install.yaml up -d --wait
```

For native backups, use explicit files instead of `--bundle`:

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw instance restore --database /input/db/mtw.bak --config /input/db/mtw.ini --admin /input/db/mtw-admin.tmp --counter /input/db/pid_counter.json
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-backup.nq.gz
```

Copy matching private settings into restored `conf/cred/`.
If historical UTC migration is required, keep writers stopped and validate before upgrading:

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate
docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate --upgrade
```

### Update annual RDF

Complete the [annual editorial preparation](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates)
before the maintenance window. Use [post-operation validation](operations.md#validate-before-enabling-writes)
before enabling writes after the update.

Stop writers and take a full backup. Keep the stack stopped.
Select a fresh `MTW_DATA_VOLUME`. Keep the current SQLite volume and instance.
Put the new English dataset in `imports/rdf/`:

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf update --year 2027 --mesh /input/rdf/mesh2027.nt.gz --translations /backups/sets/before-update/translation.nt.gz
docker compose -f compose.install.yaml run --rm --no-deps mtw instance update-year --year 2027
docker compose -f compose.install.yaml up -d --wait
```

Use `translation.nt.gz` from the portable backup set.
Do not run the legacy `mesh-nt2trx.py` tool for MTW 1.8.0 annual updates.
See [CLI input limits](cli.md#commands) for legacy N-Triples inputs.
Review namespace changes separately; use `--source-ns` for a versioned source namespace.

Before enabling writes, review the missing-source report:

```text
docker compose -f compose.install.yaml exec fuseki cat /data/databases/mesh/missing-source.tsv
```

For rollback, stop writers and restore matching instance, SQLite, and RDF snapshots
into unused storage. Keep old volumes until validation completes.

## Verify Docker changes

After building the image, run each check separately:

```text
python -m pytest tests/unit/mtw tests/unit/docker -q
```

```text
python tests/docker_smoke.py
```

```text
python tests/docker_install_smoke.py
```

Add `--prefix /` to the complete installation smoke test to check a root installation.
