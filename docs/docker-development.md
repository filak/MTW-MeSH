# Fuseki for host development

For dataset selection and annual editorial checks, use
[Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets)
and [MeSH Annual Updates](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates).

See [storage and preparation rules](docker.md#storage-and-preparation-rules) for shared settings and safety requirements.
See [Docker verification](docker.md#verify-docker-changes) for checks after Docker changes.

This mode runs only Fuseki in Docker. Run the MTW app and worker on the host with SQLite,
MSSQL, or PostgreSQL. Follow [Development](../README.md#development) for prerequisites
and a new dataset.

Create `.env` from `.env.example` only if absent. Keep it for preparation and serving.
Set `MTW_DATA_VOLUME` for RDF, `MTW_MANAGEMENT_DIR` for host SQLite (default `instance/db/`),
and `MTW_JAVA_OPTIONS` for heap limits. Allow additional Docker memory for loading and indexing.

```text
docker compose build
```

## Restore

Stop writers and take matching RDF and management database backups.
Keep configuration, namespaces, private administrator file, and
`instance/conf/pid_counter.json`. Evaluate with copies.
Put backups in `imports/rdf/` and `imports/db/`.
Select a fresh RDF volume and an unused SQLite filename:

```text
docker compose run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-backup.nq.gz --management-db /input/db/mtw-backup.bak --management-name mtw.db
```

## Development updates

Stop writers and take matching backups. Select a fresh `MTW_DATA_VOLUME` in `.env`.
Keep the old volume for rollback. Put RDF inputs in `imports/rdf/`:

```text
docker compose run --rm --no-deps mtw rdf update --year 2027 --mesh /input/rdf/mesh2027.nt.gz --backup /input/rdf/mesh-backup.nt.gz
```

Use `--backup` only with N-Triples containing translation predicates in
`http://www.medvik.cz/schema/mesh/vocab/#`. For N-Quads or additional predicates,
use a reviewed export with `--translations /input/rdf/translation.nt.gz`.

Before enabling writes, verify translations and review `/data/missing-source.tsv`.
Use `--source-ns` for a reviewed versioned namespace.

## Start and validate

```text
docker compose up -d --wait fuseki
docker compose logs fuseki
```

The dataset is at <http://127.0.0.1:3030/mesh/>.
The GUI at <http://127.0.0.1:3030/> allows anonymous administration on host loopback only.
Use preparation tools to manage datasets; do not create or delete them in the GUI.
To enable the GUI on an existing prepared volume, keep `.env`, build again, then run
`docker compose up -d --wait --force-recreate fuseki`. Do not repeat `clean`.

Set the host application's main INI:

```ini
[appconf]
USE_PROP_LISTS = True

[sparqlconf]
SPARQL_HOST = http://127.0.0.1:3030/
SPARQL_DATASET = mesh
```

Match `SOURCE_NS` to the RDF. Preserve `TARGET_NS` and `TARGET_LANG` on restore or update.
Namespace changes require a separate migration.
Start the MTW app and worker. Before enabling writes, check browsing, English and translated
search, users, audit records, statistics, and exports.
After an update, read the report with:

```text
docker compose exec fuseki cat /data/missing-source.tsv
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
