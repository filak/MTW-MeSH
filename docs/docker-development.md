# Fuseki for host development

Run the app and worker on the host. For container commands, use the
[development CLI launcher](cli.md#run-the-same-command-across-deployments)
and [Compose paths](cli.md#compose-paths).

For dataset selection and annual editorial checks, use
[Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets)
and [MeSH Annual Updates](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates).

See [storage and preparation rules](docker.md#storage-and-preparation-rules) for shared settings and safety requirements.
See [Docker verification](docker.md#verify-docker-changes) for checks after Docker changes.

Follow [Development](../README.md#development) for prerequisites and a new dataset.

Create `.env` from `.env.example` only if absent. Keep it for preparation and serving.
Leave `MTW_DATA_VOLUME` unset to use the default RDF volume, `mtw-mesh-rdf-dev`.
Use `MTW_MANAGEMENT_DIR` for host SQLite (default `instance/db/`)
and `MTW_JAVA_OPTIONS` for heap limits. Allow additional Docker memory for loading and indexing.

```text
docker compose build
```

## Restore

Check [SQLite restore requirements](cli.md#instance-restore-and-administrator-options).
For pre-1.8.0 databases, complete [legacy migration](docker-legacy-upgrade.md) first.

Stop writers and take matching RDF and management database backups.
Keep configuration, namespaces, private administrator file, and
`instance/conf/pid_counter.json` if present. Evaluate with copies.
Use an unused RDF volume and SQLite destination. Stop development Fuseki.
In the [input directory](cli.md#compose-paths), place the backups in
`rdf/mesh-backup.nq.gz` and `db/mtw-backup.bak`.

If the backup set has no mtw-admin.tmp, run:

     mtw instance set-admin --login <admin>

This creates a new administrator and new keys; restored users and data are not affected.

On Linux, set `MTW_UID` and `MTW_GID` before running Compose.
Follow the [development identity and directory setup](../README.md#development).
Ensure that your host user can write to the host SQLite directory.

```text
docker compose run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-backup.nq.gz --management-db /input/db/mtw-backup.bak --management-name mtw.db
```

## Development updates

For SQLite, follow [Back up](#back-up) through the backup command.
Use `--name before-update` for the example below. Keep all services stopped.
Select a fresh `MTW_DATA_VOLUME` in `.env`.
Keep the old volume for rollback. Use `fuseki.nq.gz` from the matching backup set.
Stage `mesh_complete.ttl.gz` in the [RDF input directory](cli.md#compose-paths).
Check the [annual update inputs](cli.md#annual-update-inputs).
If you have a deletion report, add `--deleted /input/rdf/deleted_mh.txt`.

```text
docker compose run --rm --no-deps mtw rdf update --target-year 2027 --mesh /input/rdf/mesh_complete.ttl.gz --backup /backups/sets/before-update/fuseki.nq.gz
```

After a successful load, run `mtw instance update-year --target-year 2027`
on the host with the same instance and configuration.

Before enabling writes, verify translations and review `/data/databases/mesh/missing-source.tsv`.
Use `--source-ns` for a reviewed versioned namespace.

## Start and validate

Before starting the host MTW app and worker, complete README development step 5.
Set `SPARQL_HOST` in `instance/conf/mtw.ini` to the same host port for the MTW app
and worker. Keep the trailing slash. The host processes do not read
`MTW_FUSEKI_PORT` from `.env`. If `SPARQL_HOST` is omitted, they use port `3030`,
which can reach another Fuseki service.

For example, if `.env` contains `MTW_FUSEKI_PORT=7077`, set:

```ini
[appconf]
USE_PROP_LISTS = True

[sparqlconf]
SPARQL_HOST = http://127.0.0.1:7077/
SPARQL_DATASET = mesh
```

Use `http://127.0.0.1:7077/mesh/query` for validation and
`http://127.0.0.1:7077/` for the GUI in this example.

Start Fuseki after configuring the host connection:

```text
docker compose up -d --wait fuseki
docker compose logs fuseki
```

Use the host port from `MTW_FUSEKI_PORT` in `.env` (default `3030`).
The dataset is at `http://127.0.0.1:<port>/mesh/`.
The GUI at `http://127.0.0.1:<port>/` allows anonymous administration on host loopback only.
Use preparation tools to manage datasets; do not create or delete them in the GUI.
To enable the GUI on an existing prepared volume, keep `.env`, build again, then run
`docker compose up -d --wait --force-recreate fuseki`. Do not repeat `clean`.

After changing the port, recreate Fuseki with `docker compose up -d --wait fuseki`.
Restart the host MTW app and worker after changing the INI.

Match `SOURCE_NS` to the RDF. Preserve `TARGET_NS` and `TARGET_LANG` on restore or update.
Namespace changes require a separate migration.
Start the MTW app and worker. Before enabling writes, check browsing, English and translated
search, users, audit records, statistics, and exports.
After an update, read the report with:

```text
docker compose exec fuseki cat /data/databases/mesh/missing-source.tsv
```

For rollback, stop writers and the stack. Restore the previous volume name in `.env`.
If writes occurred after switching, restore matching management and RDF backups together.

## Back up

Stop the host MTW app and worker, then run:

```text
docker compose stop fuseki
docker compose run --rm --no-deps mtw backup --name development-snapshot
docker compose up -d --wait fuseki
```

Find the set in `instance/_data/backups/sets/`.
Add `--management-name FILENAME.db` if different from `mtw.db`.
Restart the host MTW app and worker after completion.
