# Move legacy data to the MTW 1.8.0 Docker installation

Use this procedure to move SQLite and RDF data from the legacy
[MTW-MeSH-Docker installation](https://github.com/Inserm-IST/MTW-MeSH-Docker)
to the complete MTW 1.8.0 installation. Use matching application and Compose revisions.
Keep the existing MeSH year during migration.
For native Windows data already backed up, start at step 2.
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

4. Create a private `legacy-transfer/` directory outside the new instance.
   Create its `instance/`, `db/`, and `rdf/` subdirectories.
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
   values. Keep the old storage separate. Run preparation only. Do not start
   the complete stack before restoring the data.
2. Copy the `legacy-transfer/` directory beside the new Compose file.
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
   Use the configured host import directory if `MTW_INPUT_DIR` differs.
5. Complete the [configuration transfer table](legacy-data-migration.md#3-transfer-configuration-into-the-new-defaults).
   Edit the newly prepared `instance/conf/mtw.ini`.
   Create `instance/conf/cred/mtw.secrets.ini` from the new private template.
   If the original counter exists, copy it to `instance/conf/pid_counter.json`.
   Set `TIMEZONE` explicitly for the historical database timestamps.
   Keep the year and RDF namespaces unchanged.
6. Validate the new configuration:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance validate
   ```

## 3. Migrate a transfer copy and restore

Run these commands from the new Compose directory. Keep services stopped.
Confirm that the destination SQLite file, triplestore, and text index do not exist.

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

2. Restore the full Fuseki dataset:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-full.nq.gz
   ```

3. Create new administrator credentials. Enter the password at the prompt:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance set-admin --login admin
   ```

4. Validate the restored instance:

   ```text
   docker compose -f compose.install.yaml run --rm --no-deps mtw instance init
   ```

   Confirm that the restored database and original counter remain present.

## 4. Start and accept the migrated installation

Keep public writes blocked. Start the new services:

```text
docker compose -f compose.install.yaml up -d --wait --wait-timeout 1800
```

Log in with the new administrator credentials. Complete
[migration acceptance](legacy-data-migration.md#4-restore-migrate-and-check)
before enabling editorial changes. Configure [HTTPS](reverse-proxy.md) for production.
Take a new [complete backup](docker.md#back-up-and-restore-the-complete-installation)
after acceptance. Perform any annual RDF update in a separate operation.
