# Docker installation and operations

Use Docker Desktop with Linux containers on Windows, or Docker Engine with Compose v2.
The complete installation needs no host Python, Java, or Jena.
It runs the MTW app, worker, and Fuseki separately with local HTTP access.
For production, use a trusted HTTPS proxy and secure cookies.
Follow [HTTPS reverse proxy](reverse-proxy.md) for production settings and checks.
For dataset choices, see [Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
See [CLI launchers](cli.md#run-the-same-command-across-deployments) and [remote Docker](cli.md#remote-docker).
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
Invoke-WebRequest "https://raw.githubusercontent.com/filak/MTW-MeSH/$env:MTW_VERSION/.env.example" -OutFile .env.example
```

On Linux:

```bash
export MTW_VERSION=1.8.0
curl -fL "https://raw.githubusercontent.com/filak/MTW-MeSH/${MTW_VERSION}/compose.install.yaml" -o compose.install.yaml
curl -fL "https://raw.githubusercontent.com/filak/MTW-MeSH/${MTW_VERSION}/.env.example" -o .env.example
```

Run all commands from the Compose directory. To create the optional `.env` from the
shared [`.env.example`](../.env.example), use the command for your platform.
Keep an existing `.env`.

On Windows:

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
```

On Linux:

```bash
if [ ! -e .env ]; then cp .env.example .env; fi
```

Use it for Docker paths, ports, volumes, runtime IDs, and build source only.
Leave `MTW_DATA_VOLUME` unset to use `mtw-mesh-rdf-prod` for the complete
installation or `mtw-mesh-rdf-dev` for development.
For a fresh installation, the selected volume must be empty or not yet exist.
Remove an old `MTW_DATA_VOLUME` override from `.env` and your shell to use the default.
For an existing installation, keep its current `MTW_DATA_VOLUME` setting unless
you intend to select different storage.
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
Put the selected file in the [RDF input directory](cli.md#compose-paths). Set its container path in `instance/conf/mtw.ini`.

```ini
[rdf]
MESH_FILE = /input/rdf/mesh2027.nt.gz
```

Use the actual local filename. Verify that the file matches `TARGET_YEAR`.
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
Fuseki is available on the host at `http://127.0.0.1:<port>/mesh/` without a GUI.
Use `MTW_FUSEKI_PORT` from `.env` for `<port>` (default `3030`).
The container MTW app and worker use `http://fuseki:3030/` regardless of this host port.
For a host MTW app and worker, match `SPARQL_HOST` to the published port as described in
[host connection settings](docker-development.md#start-and-validate).
The worker stays internal.

## Storage and preparation rules

Both Compose files use `FUSEKI_BASE=/data` and the host `instance/conf/mesh.ttl`.
Match the assembler to the dataset as described in [Fuseki storage](cli.md#fuseki-storage).
For volumes from the previous generated storage layout, restore a matching backup
into a fresh volume before switching to this layout. Keep the old volume for recovery.
The CLI refuses to initialize a different triplestore beside legacy preparation metadata.


Use [Compose paths](cli.md#compose-paths) to locate imports and backups.
Use forward slashes in Windows paths. Check existing shell and `.env` overrides.
Keep the instance logs directory writable. Changing paths does not move files.
`MTW_DATA_VOLUME` holds live RDF. The complete installation uses
`MTW_SQLITE_VOLUME` for SQLite. Development uses a host directory instead.
Host database files are not imported automatically.
Stop the host MTW app and worker before sharing their instance with the complete installation.
Stop development Fuseki if it shares a volume or port.

Use a fresh volume for each new RDF preparation.
For a failed preparation, use the [retry procedure](#retry-a-failed-rdf-preparation).
Never delete a volume during an operation.
Use `down` without `--volumes` for normal shutdown.

### Compose project isolation

`compose.yaml` defaults to project `mtw-mesh` in every checkout.
`compose.install.yaml` defaults to `mtw-mesh-install`.
Two checkouts with the same project name manage the same containers.
Running `docker compose down` in one can stop the other's services.

Before starting a separate checkout, set a unique `COMPOSE_PROJECT_NAME` in its `.env`,
such as `mtw-test-dev` or `mtw-test-local`.
Use the same value for every command in that checkout.
For a running project, stop its services with the original project name before changing this setting.
Keep its volume settings to retain its data.

For independent instances, also select distinct `MTW_DATA_VOLUME` values and host ports.
For complete installations, also select distinct `MTW_SQLITE_VOLUME` and `MTW_INSTANCE_DIR` values.
The explicit volume names do not change with `COMPOSE_PROJECT_NAME`.

### Retry a failed RDF preparation

1. Correct the reported error. For a missing input, check the host file and its
   container path before retrying.
2. Stop Fuseki and all writers.

   ```
   docker compose down
   ```

3. Repeat the failed `rdf clean`, `rdf restore`, or `rdf update` command with `--retry`.
   Keep the same volume and input options. For example:

   ```text
   docker compose run --rm --no-deps mtw rdf clean --retry --mesh /input/rdf/mesh2026.nt.gz
   ```

   For the complete installation, add `-f compose.install.yaml` after `docker compose`.
   See [RDF preparation retry](cli.md#rdf-preparation-retry) for requirements and retained files.
   If the destination is not an incomplete CLI preparation, select unused storage instead.
4. Start Fuseki, the MTW app, and the worker only after preparation succeeds.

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

Check [RDF input formats and graph limits](cli.md#rdf-input-formats) and
[SQLite restore requirements](cli.md#instance-restore-and-administrator-options).
For historical data, [migrate a transfer copy](docker-legacy-upgrade.md) before restore.
The supplied complete installation uses SQLite.

Select unused `MTW_INSTANCE_DIR`, `MTW_SQLITE_VOLUME`, and `MTW_DATA_VOLUME`.
Keep previous storage for rollback. Set `MTW_BACKUP_DIR` to the existing backup parent.
Do not prepare the instance before restore.

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw instance restore --bundle /backups/sets/before-update
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /backups/sets/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml run --rm app-prepare
docker compose -f compose.install.yaml up -d --wait
```

For separate native SQLite and RDF backups, use this procedure in place of
the bundle commands above.

1. Select unused storage as above. Run `docker compose -f compose.install.yaml run --rm app-prepare`.
2. Copy the matching configuration, administrator keys, counter, and private
   settings into the new instance. Check the [configuration checklist](legacy-data-migration.md#3-transfer-configuration-into-the-new-defaults).
3. Stage both backups in the [input directory](cli.md#compose-paths). Run these
   commands in order. Stop if a command fails.

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance restore-sqlite --database /input/db/mtw.bak
   docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-backup.nq.gz
   docker compose -f compose.install.yaml up -d --wait
   ```

For either procedure, [validate the restored installation](operations.md#validate-before-enabling-writes)
before enabling writes.

### Update annual RDF

Complete the [annual editorial preparation](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates)
before the maintenance window. Use [post-operation validation](operations.md#validate-before-enabling-writes)
before enabling writes after the update.

Follow [Back up](#back-up) through the backup command. Keep the stack stopped.
Select a fresh `MTW_DATA_VOLUME`. Keep the current SQLite volume and instance.
Stage `mesh_complete.ttl.gz` in the [RDF input directory](cli.md#compose-paths).
Check the [annual update inputs](cli.md#annual-update-inputs) before running the update.
If you have a deletion report, add `--deleted /input/rdf/deleted_mh.txt`.

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw rdf update --target-year 2027 --mesh /input/rdf/mesh_complete.ttl.gz --backup /backups/sets/before-update/fuseki.nq.gz
docker compose -f compose.install.yaml run --rm --no-deps mtw instance update-year --target-year 2027
docker compose -f compose.install.yaml up -d --wait
```

Review namespace changes separately; use `--source-ns` for a versioned source namespace.

Before enabling writes, review the missing-source report:

```text
docker compose -f compose.install.yaml exec fuseki cat /data/databases/mesh/missing-source.tsv
```

For rollback, stop writers and restore matching instance, SQLite, and RDF snapshots
into unused storage. Keep old volumes until validation completes.

## Verify Docker changes

These checks are for developers in a repository checkout.
They require host Python and the [development dependencies](../README.md#development).
The smoke tests also require Docker and build images from the checkout.
They create disposable projects with synthetic data; they do not validate an existing installation.
For an existing installation, use [post-operation validation](operations.md#validate-before-enabling-writes).
Run each check separately:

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

The complete installation smoke test removes its containers, volumes, and image.
It retains the shared Docker build cache for later builds.
