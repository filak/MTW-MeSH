# Upgrade a legacy Windows installation

Use this procedure to upgrade a native Windows MTW 1.7.7 installation with SQLite
to MTW 1.8.0 and load the new MeSH year in one maintenance window.
Replace `<YEAR>` with the new MeSH year before running commands.
Use your actual input filenames.

Keep `SPARQL_DATASET`, `FUSEKI_BASE`, and the dataset paths unchanged.
Use the full Fuseki backup directly with `mtw rdf update --backup`.
Pass the N-Quads backup directly to `--backup` as shown in step 5.

Use the [legacy data transfer checklist](legacy-data-migration.md) for the required
files and configuration comparison. Its separate old-year validation sequence
is not used in this combined Windows procedure.
For the old Docker installation, use [the Docker upgrade checklist](docker-legacy-upgrade.md).
For MSSQL, use backend-native backup and restore and [UTC migration](database.md#utc-database-migration).
Use the commands below for SQLite installations.

## 1. Prepare the maintenance window

Record the service names, startup arguments, service accounts, selected INI,
database filename, Fuseki base, ports, prefix, and proxy settings.
Record the current year, source namespace, target namespace, and target language.
Keep the old service definitions and package for rollback.
Keep the old Java, Jena, and Fuseki installations and their startup settings.
Reserve space to retain both the old triplestore and its matching text index.

The examples use these paths:

| Item | Example |
| --- | --- |
| Old package | `C:\Programs\MTW-old` |
| New package | `C:\Programs\MTW-new` |
| Fuseki base (unchanged) | `E:\apache-jena-data5` |
| Private backup set | `D:\MTW\upgrade-backup` |
| RDF input directory | `C:\Programs\MTW-new\instance\_data\imports\rdf` |

Create an unused private backup directory. Protect it with Windows ACLs.
Rehearse on copies before production use. If the old installation resumes writes,
take fresh matching backups before the production switch.

Complete the [annual editorial preparation](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates).
Prepare the reviewed new English RDF, including inactive records where required.
See [source input preparation](rdf.md#prepare-optional-source-and-translation-inputs).
Keep the source namespace compatible with the existing translation data.

## 2. Stop writers and back up the legacy installation

Put the public site into maintenance mode. Stop the MTW app, worker, scheduled
jobs, and other writers. Leave Fuseki running until its backup completes.

### RDF backup

In the Fuseki administration UI, select the existing dataset, normally `mesh`.
Start its backup operation. Wait for successful completion.
Copy the completed `.nq.gz` file to `D:\MTW\upgrade-backup\mesh_bkp.nq.gz`.
Check that the file is nonempty and no longer growing.
See [full Fuseki backup](legacy-data-migration.md#full-fuseki-backup) for the
server backup location and alternatives when the UI is unavailable.

Stop Fuseki after the backup completes. Keep all services stopped.
Keep `configuration/mesh.ttl`. Move the old storage aside in step 5,
after the complete matching backup set is available.

### Management database and installation files

Copy the old package and Fuseki configuration into the backup set.
If the SQLite database is outside the old package, copy it into the backup set
with all services stopped. Record its original path.
Include the selected INI files, private settings, site-specific resources,
service/proxy settings, `instance/conf/mtw-admin.tmp`, and the original
`instance/conf/pid_counter.json` if present.
If the original key file is missing, stop and recover it.
Preserve the existing counter contents and administrator credentials.

Install the matching new CLI as described in [CLI installation](cli.md#use-the-windows-executable).
With all writers stopped, back up SQLite using the old installation's actual INI:

```text
mtw instance backup-sqlite --instance-dir C:/Programs/MTW-old/instance --config C:/Programs/MTW-old/instance/conf/mtw.ini --backup-dir D:/MTW/upgrade-backup --name management.bak
```

Confirm that the selected INI names the old database.
Keep `D:\MTW\upgrade-backup\db\management.bak` and the full RDF backup from the
same maintenance window. A translation-only file does not replace the full backup.

## 3. Prepare the new package and configuration

Unpack the new Windows distribution into `C:\Programs\MTW-new`.
Keep its executables, static files, templates, and resources together.
Keep the old package as a rollback copy.
Install the [native RDF prerequisites](rdf.md#prerequisites).
Use a CLI from the same release as the Windows package.

Add the new package directory to `PATH`.
Run the remaining commands from `C:\Programs\MTW-new` in one PowerShell session.
Remove environment overrides that select the old package, INI, or database.

```text
mtw instance prepare
```

Compare the new `instance/conf/mtw.ini` with the old INI using the
[configuration transfer table](legacy-data-migration.md#3-transfer-configuration-into-the-new-defaults).
Create the private settings file as specified there.
Keep the old year until step 5. Preserve the language, namespaces, and workflow settings.
Use the same main INI for the app and worker.
Copy the original administrator key file and counter to the same relative paths
in the new instance to retain the administrator credentials.
If the administrator key file is unavailable, create new administrator credentials:

```text
mtw instance set-admin --login admin
```

Enter the new password at the prompt. See the
[administrator options](cli.md#instance-restore-and-administrator-options).
If the original counter is missing, complete the
[counter procedure](legacy-data-migration.md#missing-concept-counter)
before the restore step.

Verify that the CLI selects the installed Java, Jena, and Fuseki and the existing
`FUSEKI_BASE`. Keep settings that already resolve correctly. Add only missing
values through the supported [CLI configuration](cli.md#select-configuration).
Retain the reviewed [Java memory setting](rdf.md#native-java-memory).
Keep current packaged resources. Transfer reviewed site-specific customizations.

Keep the existing `[sparqlconf] SPARQL_DATASET` value.
For `SPARQL_DATASET = mesh`, the assembler must use `databases/mesh`,
`indexes/mesh`, and `fuseki:name "mesh"`.
Keep `instance/conf/mesh.ttl` and these values unchanged during the update.
See [CLI configuration](cli.md#select-configuration) for matching requirements.

## 4. Migrate a transfer copy and restore the management database

Confirm that the selected destination SQLite file does not exist.
Use a destination separate from the old installation's database.
Keep the original database unchanged for rollback.
Keep all services stopped. Confirm that `D:/MTW/upgrade-work/db/management.db`
does not exist. Make a separate transfer copy in PowerShell:

```powershell
New-Item -ItemType Directory -Force D:/MTW/upgrade-work/db
Copy-Item -LiteralPath D:/MTW/upgrade-backup/db/management.bak -Destination D:/MTW/upgrade-work/db/management.db
```

Verify `[appconf] TIMEZONE` before migration.
It must describe the historical timestamps, for example `Europe/Prague`.
Validate first. Apply the migration only after validation succeeds:

```text
mtw database migrate --instance-dir D:/MTW/upgrade-work --config C:/Programs/MTW-new/instance/conf/mtw.ini --set appconf.SQLITE_DB=management.db --set appconf.DATABASE_NAME=management.db
mtw database migrate --instance-dir D:/MTW/upgrade-work --config C:/Programs/MTW-new/instance/conf/mtw.ini --set appconf.SQLITE_DB=management.db --set appconf.DATABASE_NAME=management.db --upgrade --vacuum
```

Keep the reported `.pre-utc-*.bak` file.
See [UTC migration](database.md#utc-database-migration) for validation failures.
Restore the migrated copy. CLI restore rejects unversioned legacy databases:

```text
mtw instance restore-sqlite --database D:/MTW/upgrade-work/db/management.db
```

Keep the restored database and continue with the RDF import below.

## 5. Retain the old RDF storage and import the new year

1. Verify the complete backup set from step 2. Keep the original backup files
   outside the live storage directories.
   Review [translation input limits](cli.md#commands) before clearing storage.
   If additional predicates or named graphs must be retained, prepare a reviewed
   transfer procedure before continuing.
2. Confirm that Fuseki, the MTW app, the worker, and other writers are stopped.
3. Move `E:\apache-jena-data5\databases\mesh` to
   `E:\apache-jena-data5\databases\mesh-before-upgrade`.
   Move `E:\apache-jena-data5\indexes\mesh` to
   `E:\apache-jena-data5\indexes\mesh-before-upgrade`.
   Confirm that both rollback destinations are unused before moving either directory.
   Use your actual base and dataset name. Retain both directories unchanged
   until validation is complete. Reserve them for rollback with the original Jena/Fuseki runtime.
   Keep `E:\apache-jena-data5\configuration\mesh.ttl` and the selected
   `instance/conf/mesh.ttl`. Keep their dataset name and storage paths unchanged.
   Both configured storage directories must be empty or absent.
   The CLI does not clear them automatically.
   If `rdf update` reports `Triplestore destination is not empty` or
   `Index destination is not empty`, check both storage directories before retrying.
4. Copy the full Fuseki backup of Your mesh dataset and the new official English MeSH RDF dataset into
   `instance\_data\imports\rdf`. The examples use `mesh_bkp.nq.gz` and
   `mesh_complete.ttl.gz`.
5. Import the new English data with the retained translations:

   ```text
   mtw rdf update --target-year "<YEAR>" --mesh mesh.nt.gz --backup mesh_bkp.nq.gz
   ```

   If you already have a reviewed file containing only translation triples,
   put it in the same input directory and use this command instead:

   ```text
   mtw rdf update --target-year "<YEAR>" --mesh mesh.nt.gz --translations translation.nt.gz
   ```

   Select the input with the [RDF update route reference](cli.md#select-an-rdf-update-route).
   Use exactly one of `--backup` and `--translations`. Filenames without a
   directory select files in the instance's `_data/imports/rdf` directory.
   See [CLI input filenames](cli.md#rdf-input-filenames).
6. Review `E:\apache-jena-data5\databases\mesh\missing-source.tsv` with the
   editorial team. Check custom concepts and inactive records.
7. After a successful import and report review, apply the year change:

   ```text
   mtw instance update-year --target-year "<YEAR>"
   mtw instance init
   ```

   Confirm that the restored database, selected counter, and administrator keys remain present.
   If preparation fails, keep services stopped and retain the partial storage for
   diagnosis. Restore the matching backup or clear the failed storage before retrying.

## 6. Start services and validate

Configure the new app and worker services using [Windows service setup](windows.md#install-windows-services).
Keep the old definitions available but stopped. Prevent their automatic restart.
Set the new services' startup directory to the new package directory.
Use `--config conf/mtw.ini` in both packaged app and worker arguments.
Give the service accounts access to the instance, RDF storage, and backup paths.

For Fuseki, use the new package's `mtw.exe` with these service arguments:

```text
rdf serve --instance-dir C:/Programs/MTW-new/instance --config C:/Programs/MTW-new/instance/conf/mtw.ini
```

Keep the same Fuseki base, dataset name, and storage paths.
Start Fuseki, then the worker, then the app.
Review proxy ports, prefix, hostname, and [HTTPS settings](reverse-proxy.md).
Keep public writes blocked during validation.

Complete [post-operation validation](operations.md#validate-before-enabling-writes).
Check the new year, users, audit history, custom concepts, translated records,
search, and exports. Confirm that namespaces and the dataset name are unchanged.
Complete editorial validation before enabling writes.
After validation, have a manager or administrator reset the initial statistics
in the Manage dashboard.

## 7. Roll back if validation fails

Stop all new services. Preserve failed storage and logs for diagnosis.

This rollback returns to MTW 1.7.7 and its original runtime. It is a manual
recovery procedure. `mtw rdf restore --backup` can rebuild RDF in unused storage
for MTW 1.8.0. To return to the legacy installation, restore the original runtime,
service settings, and database from before migration with the steps below.

1. Keep public access blocked. Stop Fuseki, the app, the worker, scheduled jobs,
   and other writers. Prevent automatic service restarts.
2. Move the new triplestore and text index out of their live paths.
   Keep them for diagnosis. Move both retained `mesh-before-upgrade` directories
   from step 5 back to their original `mesh` paths.
3. Restore the saved Fuseki configuration and old Java, Jena, and Fuseki startup
   settings. Use the original runtime with the retained storage.
4. Select the unchanged old package and instance. If any old instance files were
   changed, restore their matching copies from step 2, including the original
   database, INI files, administrator keys, and counter.
   Pair the old app with the original database from before migration.
5. Restore the recorded old service and proxy settings. Disable the new service
   definitions. Confirm that the old services select the old package, instance,
   database, and RDF storage.
6. Start the old Fuseki service, then the old worker, then the old app.
   Complete [post-operation validation](operations.md#validate-before-enabling-writes)
   against the old year before enabling writes.

If the retained triplestore or text index is unavailable, keep services stopped.
Recover the full RDF backup with a separately rehearsed procedure for the old
Jena/Fuseki version. The old package alone is not sufficient to recover RDF storage.

If new writes occurred, preserve the current state and review those edits before
restoring an older snapshot. Keep the matching backups until validation is complete.
