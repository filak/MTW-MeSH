# Move legacy data to the MTW 1.8.0 Docker installation

Use this procedure to move SQLite and RDF data from the legacy
[MTW-MeSH-Docker installation](https://github.com/Inserm-IST/MTW-MeSH-Docker)
to the complete MTW 1.8.0 installation. Use matching application and Compose revisions.
Keep the existing MeSH year for a full dataset restore.
If the new complete English RDF dataset is already prepared, use the
[prepared English dataset alternative](#use-a-prepared-complete-english-dataset).
For native Windows data already backed up, prepare the
[transfer directory](legacy-data-migration.md#prepare-the-transfer-directory),
then start at step 2.
For a transfer containing only `mtw.ini` and `mtw_db.bak`, use the
[separate Windows backup files procedure](legacy-data-migration.md#use-separate-windows-backup-files)
to arrange the available files and collect the matching RDF input.
For a native Windows destination, use [Windows upgrade](windows-legacy-upgrade.md).

Use the shared [data transfer checklist](legacy-data-migration.md) for the required
files, configuration values, and acceptance checks. If the original installation
has `pid_counter.json`, keep it unchanged.
This procedure sets new administrator credentials and application keys.

## 1. Collect the old data

1. Block public changes. Stop scheduled jobs and external writers.
2. Record the old selected INI, database filename, year, namespaces, timezone,
   ports, prefix, service arguments, and environment overrides.
3. From the old Compose directory, stop the old app and worker. In the upstream
   legacy configuration, both run in the `server` service:

   ```text
   docker compose stop server
   ```

4. Create a private `legacy-transfer/` directory with the
   [transfer directory commands](legacy-data-migration.md#prepare-the-transfer-directory).
   Run them from the old Compose directory.
   Copy the stopped container's complete instance to the host. For PowerShell:

   ```powershell
   $oldServer = docker compose ps --all --quiet server
   docker cp "${oldServer}:/app/instance/." ./legacy-transfer/instance/
   ```

   Confirm that exactly one container was selected. Use the actual service and
   instance path if your legacy Compose differs. Keep the database and any
   `-wal` and `-shm` files together. Keep the copied configuration and counter.

5. Follow [full Fuseki backup](legacy-data-migration.md#full-fuseki-backup).
   Wait for successful completion. In the upstream legacy configuration, the
   Fuseki service is `jena_fuseki` and backups are under `/fuseki/backups/`.
   Copy the completed file to the host. Replace the example timestamp filename:

   ```powershell
   $oldFuseki = docker compose ps --all --quiet jena_fuseki
   docker cp "${oldFuseki}:/fuseki/backups/mesh_TIMESTAMP.nq.gz" ./legacy-transfer/rdf/mesh-full.nq.gz
   ```

6. Stop the old stack after backup completion:

   ```text
   docker compose stop
   ```

   Keep its volumes and containers. Save the old Compose, private deployment
   files, and Fuseki assembler with the transfer set. Keep all writers stopped.

## 2. Prepare the new installation

1. Follow [download and build](docker.md#1-download-and-build) in a new directory.
   Select unused `MTW_INSTANCE_DIR`, `MTW_SQLITE_VOLUME`, and `MTW_DATA_VOLUME`
   values. Keep the old storage separate. Run preparation, then restore the data
   before starting the complete stack.
2. Copy the `legacy-transfer/` directory beside the new `compose.install.yaml`.
   If you prepared a Windows transfer set there, keep it in that location.
   Check its [directory layout](legacy-data-migration.md#prepare-the-transfer-directory).
   Keep it separate from the new `instance/`.
3. If the source is the stopped Docker instance copied in step 1, create its
   SQLite backup with the new management image:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer/instance:/legacy --volume ./legacy-transfer:/transfer mtw instance backup-sqlite --instance-dir /legacy --config /legacy/conf/mtw.ini --backup-dir /transfer --name management.bak --set appconf.SQLITE_DB=mtw.db
   ```

   Replace `/legacy/conf/mtw.ini` with the copied selected INI path.
   Replace `mtw.db` with the actual old filename under the copied `db/` directory.
   The explicit filename selects the source database despite Compose defaults.
   Stop if the backup reports an error. Keep `legacy-transfer/db/management.bak`.
   For a Windows source, use its existing checked SQLite backup instead.
4. Put `management.bak` in `instance/_data/imports/db/`.
   Put `mesh-full.nq.gz` in `instance/_data/imports/rdf/`.
   If the transfer supplies a reviewed translation export instead of a full RDF
   backup, copy only the SQLite backup here. Select the RDF input with the
   [prepared English dataset alternative](#use-a-prepared-complete-english-dataset).
   Use the configured host import directory if `MTW_INPUT_DIR` differs.
   With the default paths, run these PowerShell commands from the new Compose directory:

   ```powershell
   Copy-Item -LiteralPath ./legacy-transfer/db/management.bak -Destination ./instance/_data/imports/db/management.bak
   Copy-Item -LiteralPath ./legacy-transfer/rdf/mesh-full.nq.gz -Destination ./instance/_data/imports/rdf/mesh-full.nq.gz
   ```

   Keep the source files in `legacy-transfer/` unchanged.
5. Complete the [configuration transfer table](legacy-data-migration.md#3-transfer-configuration-into-the-new-defaults).
   Edit the newly prepared `instance/conf/mtw.ini`.
   Create `instance/conf/cred/mtw.secrets.ini` from the new private template.
   If the original counter exists, copy it unchanged to `instance/conf/pid_counter.json`.
   If it is missing, complete the [counter check](legacy-data-migration.md#missing-concept-counter).
   Set `TIMEZONE` explicitly for the historical database timestamps.
   Keep the year and RDF namespaces unchanged.
6. Validate the new configuration:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance validate
   ```

## 3. Migrate a transfer copy and restore

Run these commands from the new Compose directory. Keep services stopped.
Select unused destinations for the SQLite file, triplestore, and text index.

1. Make a separate transfer copy. Confirm that `legacy-transfer/db/management.db`
   does not exist. Keep `management.bak` unchanged. In PowerShell:

   ```powershell
   New-Item -ItemType Directory -Force ./legacy-transfer/db
   Copy-Item -LiteralPath ./instance/_data/imports/db/management.bak -Destination ./legacy-transfer/db/management.db
   ```

   Use the configured host import directory if `MTW_INPUT_DIR` differs.
   Validate the transfer copy, then apply the migration:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer:/transfer mtw database migrate --instance-dir /transfer --config /app/instance/conf/mtw.ini --set appconf.SQLITE_DB=management.db --set appconf.DATABASE_NAME=management.db
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer:/transfer mtw database migrate --instance-dir /transfer --config /app/instance/conf/mtw.ini --set appconf.SQLITE_DB=management.db --set appconf.DATABASE_NAME=management.db --upgrade --vacuum
   ```

   Continue only if validation succeeds. Keep the reported pre-migration backup.
   See [UTC migration](database.md#utc-database-migration) for validation failures.
   Restore the migrated copy:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer:/transfer mtw instance restore-sqlite --database /transfer/db/management.db
   ```

2. Restore the full Fuseki dataset. To load prepared English RDF instead, replace
   this step with the [prepared English dataset alternative](#use-a-prepared-complete-english-dataset):

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-full.nq.gz
   ```

3. Create new administrator credentials. Enter the password at the prompt:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance set-admin --login admin
   ```

4. If the original counter is missing, complete the
   [counter check](legacy-data-migration.md#missing-concept-counter) before
   initialization. After the RDF restore or preparation in step 3.2 succeeds,
   start only Fuseki for this check:

   ```text
   docker compose -f compose.install.yaml up -d --no-deps --wait --wait-timeout 1800 fuseki
   ```

   Keep the app, worker, and external writers stopped. Use the same Compose
   project, instance, and RDF volume as the restore. The host query endpoint is
   `http://127.0.0.1:<MTW_FUSEKI_PORT>/mesh/query`. The default port is `3030`.
   Use the `MTW_FUSEKI_PORT` value from the installation's `.env` or environment.

   Save the query from the counter check as `counter-check.rq`. Replace its
   prefix, target year, and predicate as instructed there. In PowerShell, submit
   it with the following command. Replace `3030` if the host port differs:

   ```powershell
   Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:3030/mesh/query' -ContentType 'application/x-www-form-urlencoded' -Headers @{ Accept = 'application/sparql-results+json' } -Body @{ query = (Get-Content -Raw -LiteralPath ./counter-check.rq) }
   ```

   Record the returned `boolean` value. If it is `false`, the counter check
   permits an empty counter. If it is `true`, restore or reconcile the matching
   counter as directed by the counter procedure. If the request fails, resolve
   the error and repeat the check before selecting a counter.
   After the check, stop Fuseki:

   ```text
   docker compose -f compose.install.yaml stop fuseki
   ```

   Validate the restored instance with the selected counter:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance init
   ```

   If the counter check permits an empty counter, use this command instead:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance init --empty-counter
   ```

   Confirm that the restored database and selected counter remain present.

### Use a prepared complete English dataset

Use this alternative in place of step 3.2 when the new complete English RDF
dataset, `mesh_complete.nt.gz`, is already prepared.
The file must contain the complete English source for the selected year,
including required inactive records. See
[RDF preparation](rdf.md#prepare-optional-source-and-translation-inputs).
Use this route when translations need separate review before import.
For recovery of historical inactive records from the full backup, select
`rdf update --backup` with the [RDF update route reference](cli.md#select-an-rdf-update-route).
If the English dataset year differs from the old year, complete the
[annual editorial preparation](rdf.md#annual-update) before loading it.
Review namespace compatibility with the [RDF input rules](cli.md#rdf-input-formats).
Keep the matching legacy database, available instance files, selected counter,
and original RDF backup or translation export.
Complete the database migration and restore in step 3.1 first.
Keep all services stopped and use unused RDF storage.

1. Copy `mesh_complete.nt.gz` into `instance/_data/imports/rdf/`.
   Use the configured host import directory if `MTW_INPUT_DIR` differs.
2. Select the translation input. If the transfer already includes a reviewed
   translation export, copy it into `legacy-transfer/rdf/` and use its actual
   `/transfer/rdf/` filename in step 3. Otherwise, extract translations from the
   old full dataset backup. Run this command from the new Compose directory:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer:/transfer mtw tools nt2trx /input/rdf/mesh-full.nq.gz --out /transfer/rdf/translation
   ```

   Keep the exact output filename reported by the tool, such as
   `legacy-transfer/rdf/translation_YYYY-MM-DD.nt.gz`.
   Review the extracted labels, notes, custom concepts, identifiers, and language tags.
   The tool selects predicates in `http://www.medvik.cz/schema/mesh/vocab/#`
   from all input graphs and writes triples without graph names.
   Confirm that this selection covers the required translation data.
   See the maintained [tool reference](cli.md#tool-arguments-and-outputs).
3. Load the complete English RDF and accepted translation file. Replace `<YEAR>`
   with the English dataset year. Replace `YYYY-MM-DD` with the reported date:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --volume ./legacy-transfer:/transfer mtw rdf update --target-year "<YEAR>" --mesh /input/rdf/mesh_complete.nt.gz --translations /transfer/rdf/translation_YYYY-MM-DD.nt.gz
   ```

   Review `/data/databases/mesh/missing-source.tsv` before enabling writes.
   To read the report while services are stopped, run:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps --entrypoint cat mtw /data/databases/mesh/missing-source.tsv
   ```

4. Continue with steps 3.3 and 3.4 to set administrator credentials and initialize
   the instance. If the original counter is missing, complete the
   [counter procedure](legacy-data-migration.md#missing-concept-counter) during
   step 3.4. Preserve the target namespace, language, and original counter when present.
5. If the English dataset year differs from the old year, resolve the missing-source
   report before applying the year change:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance update-year --target-year "<YEAR>"
   ```

   Then continue with step 4 below and complete the annual editorial validation.

## 4. Start and accept the migrated installation

Keep public writes blocked. Start the new services:

```text
docker compose -f compose.install.yaml up -d --wait --wait-timeout 1800
```

Log in with the new administrator credentials. Complete
[migration acceptance](legacy-data-migration.md#4-restore-migrate-and-check)
before enabling editorial changes. Configure [HTTPS](reverse-proxy.md) for production.
Take a new [complete backup](docker.md#back-up-and-restore-the-complete-installation)
after acceptance. For the full dataset restore path, perform any annual RDF update
in a separate operation.
