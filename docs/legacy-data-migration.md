# Move legacy data to MTW 1.8.0

Use this checklist for MTW 1.7.x data from Windows or the legacy Docker stack.
For a full dataset restore, keep the existing MeSH year during the move.
Validate the migrated installation before starting an annual MeSH update.
For a Docker destination with the new complete English RDF dataset already prepared, use the
[prepared English dataset alternative](docker-legacy-upgrade.md#use-a-prepared-complete-english-dataset).

## 1. Select the destination procedure

| Destination | Procedure after collecting the data below |
| --- | --- |
| Native Windows with SQLite | [Windows upgrade, step 3](windows-legacy-upgrade.md#3-prepare-the-new-package-and-configuration) |
| Complete Docker installation with SQLite | [Docker upgrade, step 2](docker-legacy-upgrade.md#2-prepare-the-new-installation) |

The transfer files are the same for both destinations. A Windows source can move
to Docker. A Docker source can move to Windows. Use the source backup instructions
first, then the destination restore instructions.

For MSSQL or PostgreSQL, use a backend-native backup and restore into a separate
database. Keep the same backend. Use the procedures below for SQLite transfers.
Review [database migration limits](database.md#utc-database-migration) before proceeding.

## 2. Collect one matching transfer set

Block public changes. Stop the old MTW app, worker, scheduled jobs, and external
writers. Leave Fuseki running only until its dataset backup finishes.
Keep all writers stopped until the transfer set is complete.

Create a new private directory for each transfer attempt. Collect these files:

| File or record | Required content |
| --- | --- |
| `db/management.bak` | Complete SQLite backup with users, audit history, and management state |
| `rdf/mesh-full.nq.gz` | Complete Fuseki dataset, including all graphs and translations. The [prepared English dataset route](docker-legacy-upgrade.md#use-a-prepared-complete-english-dataset) can use a separate reviewed translation export instead. |
| `instance/` | Available original INI files, counter, administrator keys, private settings, and customized resources. Copy the complete old instance when available. For separate backup files, use the [backup-only transfer](#use-separate-windows-backup-files). |
| Deployment record | Service arguments, environment overrides, ports, prefix, proxy settings, Fuseki assembler and storage paths, historical timezone, and application version |

If the original installation has `pid_counter.json`, keep it unchanged.
The file is optional in the original installation. If it is absent, follow
[missing concept counter](#missing-concept-counter). Preserve an existing counter's contents.
If available, retain the old administrator key file, `conf/mtw-admin.tmp`, in the
transfer set. Windows restoration preserves it. If it is unavailable, follow the
[backup-only transfer](#use-separate-windows-backup-files) instructions.
The legacy Docker procedure explicitly creates new administrator credentials and
application keys.

Protect the transfer set as private data. It contains credentials and user data.
Keep it outside the new live instance. Retain the old installation and storage.

### Prepare the transfer directory

Use `legacy-transfer/` as the transfer directory for the Docker destination.
For an old Docker source, run the commands below from the old Compose directory.
For an already backed-up Windows source, run them from the new Compose directory.
Select a directory where `legacy-transfer/` does not yet exist.
In PowerShell:

```powershell
New-Item -ItemType Directory ./legacy-transfer
New-Item -ItemType Directory ./legacy-transfer/instance, ./legacy-transfer/db, ./legacy-transfer/rdf
```

If the complete old instance is available, populate the directory as follows.
If you have separate Windows backup files, use the
[backup-only alternative](#use-separate-windows-backup-files).

```text
legacy-transfer/
  instance/                 Contents of the complete old instance directory
    conf/                   Old configuration, keys, and counter if present
    db/                     Old SQLite file and any matching -wal and -shm files
  db/
    management.bak          Checked SQLite backup
  rdf/
    mesh-full.nq.gz          Completed full Fuseki dataset backup
```

Copy the contents of the old instance directly into `legacy-transfer/instance/`.
Confirm that the copied configuration is under `legacy-transfer/instance/conf/`.
If the old database uses an external location, retain it with its companion files
and record that location in the deployment record.
Keep the deployment record, old Compose files, and Fuseki configuration with this set.

For an old Docker source, follow [Docker data collection](docker-legacy-upgrade.md#1-collect-the-old-data)
to copy the instance and RDF backup. Create `db/management.bak` with the new image
in [Docker preparation, step 3](docker-legacy-upgrade.md#2-prepare-the-new-installation).

For a Windows source, first complete [Windows backup](windows-legacy-upgrade.md#2-stop-writers-and-back-up-the-legacy-installation).
Then copy the stopped old instance and the checked backups into the transfer directory.
The following PowerShell example uses the Windows guide's backup paths.
Replace the old instance path with the actual location:

```powershell
Get-ChildItem -LiteralPath C:/Programs/MTW-old/instance -Force | Copy-Item -Destination ./legacy-transfer/instance/ -Recurse -Force
Copy-Item -LiteralPath D:/MTW/upgrade-backup/db/management.bak -Destination ./legacy-transfer/db/management.bak
Copy-Item -LiteralPath D:/MTW/upgrade-backup/mesh_bkp.nq.gz -Destination ./legacy-transfer/rdf/mesh-full.nq.gz
```

Before restoring, place the completed `legacy-transfer/` directory beside the new
`compose.install.yaml`. Keep the new live instance at a separate path.
Keep `management.bak` and `mesh-full.nq.gz` unchanged during migration.
Create the working `db/management.db` copy later, as directed by the Docker guide.

### Use separate Windows backup files

Use this alternative when the Windows transfer contains `mtw.ini` and
`mtw_db.bak` instead of a complete old instance directory.
These files supply the old configuration and SQLite backup. Obtain the matching
full RDF backup to complete the transfer set. For a separately reviewed translation
export, select the [prepared English dataset route](docker-legacy-upgrade.md#use-a-prepared-complete-english-dataset)
and the [RDF update inputs](cli.md#select-an-rdf-update-route).

For a Docker destination, create the directories with the
[transfer directory commands](#prepare-the-transfer-directory).
Then run the following PowerShell commands from the new Compose directory.
Replace `D:/MTW/windows-backup` with the directory containing the supplied files:

```powershell
New-Item -ItemType Directory ./legacy-transfer/instance/conf
Copy-Item -LiteralPath D:/MTW/windows-backup/mtw.ini -Destination ./legacy-transfer/instance/conf/mtw.ini
Copy-Item -LiteralPath D:/MTW/windows-backup/mtw_db.bak -Destination ./legacy-transfer/db/management.bak
```

`management.bak` is the example filename used by the remaining Docker steps.
The copy above gives `mtw_db.bak` that name in the transfer directory.
Keep the supplied files unchanged. When the full RDF backup is available, copy
it separately. Replace the source filename with the actual backup filename:

```powershell
Copy-Item -LiteralPath D:/MTW/windows-backup/mesh_bkp.nq.gz -Destination ./legacy-transfer/rdf/mesh-full.nq.gz
```

Record the available files and resolve these items before acceptance:

| Missing file or setting | Action |
| --- | --- |
| `conf/mtw-admin.tmp` | For Docker, create new administrator credentials in the destination procedure. For native Windows, use the administrator setup in [Windows preparation](windows-legacy-upgrade.md#3-prepare-the-new-package-and-configuration). |
| `conf/pid_counter.json` | Complete the [counter check](#missing-concept-counter) before selecting an empty template. |
| Private settings | Create the destination private INI from its supplied example. Supply the required credentials from the site's private records. Use the [configuration transfer table](#3-transfer-configuration-into-the-new-defaults). |
| Customized resources | Compare site records with the new packaged resources. Restore required site customizations from a matching backup. Record acceptance of packaged defaults when applicable. |
| Historical timezone or deployment settings | Obtain the values from the operator or service records. Record the historical `TIMEZONE` before database migration. |

For Docker, continue at [new installation preparation](docker-legacy-upgrade.md#2-prepare-the-new-installation).
Use the supplied SQLite backup in place of the old-instance backup step.
The next step copies `legacy-transfer/db/management.bak` into the import directory.
For native Windows, select the supplied backup's actual path when making the
separate working database copy in [Windows migration](windows-legacy-upgrade.md#4-migrate-a-transfer-copy-and-restore-the-management-database).

### Missing concept counter

If the original counter is missing, check the RDF dataset selected for the new
installation. Use the configured `PID_PREFIX_CONCEPT` and `TARGET_YEAR`.
See the [counter rules](cli.md#database-upgrades-and-recovery).
Keep the app, worker, and other writers stopped during this check.
With Fuseki running, submit this query to the selected dataset's SPARQL endpoint.
Replace `F2027` with the configured prefix followed by the target year.
Replace the predicate IRI if `TRX_NS_VOCAB` differs:

```sparql
ASK {
  {
    ?concept <http://www.medvik.cz/schema/mesh/vocab/#identifier> ?identifier .
  } UNION {
    GRAPH ?graph {
      ?concept <http://www.medvik.cz/schema/mesh/vocab/#identifier> ?identifier .
    }
  }
  FILTER(STRSTARTS(STR(?identifier), "F2027"))
}
```

If the result is `false`, use the empty template supplied with MTW 1.8.0.
Identifiers from earlier years do not change this decision.
If the result is `true`, restore the matching counter or reconcile its allocation
state with the RDF data before allocation. If the query fails, complete the check
before selecting a counter. Stop Fuseki again before offline restore operations.

For complete Docker, restore the data and set the administrator credentials first.
If the check permits an empty counter, initialize with:

```text
docker compose -f compose.install.yaml run --rm --no-deps mtw instance init --empty-counter
```

This command copies `resources/mtw/pid_counter.json` to `conf/pid_counter.json`
when the destination is missing. It preserves an existing counter.
For a restored database, `instance init` requires `--empty-counter` to select
the empty template. A new database receives the empty template automatically.

For native Windows, create the counter before the explicit instance restore.
From the new installation directory, run:

```powershell
Copy-Item -LiteralPath ./instance/resources/mtw/pid_counter.json -Destination ./instance/conf/pid_counter.json
```

Keep this new file in `conf/` for the Windows initialization step.

### SQLite from Windows

Follow [Windows database backup](windows-legacy-upgrade.md#management-database-and-installation-files).
Use the old selected INI and the matching new management CLI. Keep the resulting
`db/management.bak` with the RDF backup from the same maintenance window.

### SQLite and instance files from Docker

Follow [legacy Docker data collection](docker-legacy-upgrade.md#1-collect-the-old-data).
Copy the stopped old instance to the host before creating the SQLite backup.
Keep any SQLite `-wal` and `-shm` files with the database until the backup succeeds.

### Full Fuseki backup

In the old Fuseki administration UI, select the existing dataset, normally `mesh`.
Start its backup operation. Wait for successful completion. Copy the completed
gzip-compressed N-Quads file from the server's `backups/` directory into the transfer
set as `rdf/mesh-full.nq.gz`. Check that it is nonempty and no longer growing.
See [Fuseki backup and task status](https://jena.apache.org/documentation/fuseki2/fuseki-server-protocol.html#backup).

If the UI is unavailable but the administration interface is enabled, use an
authorized administration client. For example, in PowerShell:

```powershell
$backupTask = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:3030/$/backup/mesh'
Invoke-RestMethod -Uri ('http://127.0.0.1:3030/$/tasks/' + $backupTask.taskId)
```

Use the old address, dataset name, and required authentication. Repeat the status
request until the task finishes successfully. Keep Fuseki running until the backup completes.
For Docker, copy the completed file to the host before removing any container.

If neither administration method is available, stop Fuseki. For confirmed TDB2
storage, use the matching old Jena distribution and its existing Java environment.
For example, on Windows:

```powershell
& 'C:\Programs\apache-jena-old\bat\tdb2_tdbbackup.bat' '--loc=D:\Fuseki-old\databases\mesh'
```

Use the actual triplestore path from the old assembler. Copy the completed `.nq.gz`
file from its `Backups/` directory into the transfer set. Check the command result
and backup date. See [Jena backup](https://jena.apache.org/documentation/tdb2/tdb2_admin.html#backup).
For TDB1, obtain a compatible full export before continuing.

Keep the full N-Quads file for recovery with `mtw rdf restore`.
Pass the file directly to `--backup` in the destination restore procedure.

## 3. Transfer configuration into the new defaults

Prepare an unused destination with the selected release's installation procedure.
Review the new `conf/mtw.ini` against every section of the old selected INI.
Include old environment and service overrides in that comparison.
Use this table to record each retained or changed value.

| Section or file | Preserve from the old installation | Review for the destination |
| --- | --- | --- |
| `[sparqlconf]` | `TARGET_LANG`, `TARGET_NS`, `SOURCE_NS`, `SOURCE_NS_VOCAB`, `TRX_NS_VOCAB`, and any explicit `MESH_RDF` or `MESH_WEB` values | Set `SPARQL_HOST` and `SPARQL_DATASET` for the new service. |
| `[appconf]` data settings | `TARGET_YEAR`, `PREV_YEAR_DEF`, `PREV_YEARS`, `CREATED_AFTER`, `REVISED_AFTER`, and `PID_PREFIX_CONCEPT` when configured | Set `TIMEZONE` to the historical timestamps' IANA timezone before migration. |
| `[appconf]` database | Existing backend and database identity | For native SQLite, set `SQLITE_DB` to the intended destination filename. Remove a conflicting legacy `DATABASE_NAME`. Complete Docker uses `mtw.db` in its new SQLite volume. |
| `[appconf]` export and links | Applicable `MARC_*`, `AUT_LINK`, `MESH_BROWSER_LINK`, and `QUERY_LINKS` settings | `AUT_LINK` and `MESH_BROWSER_LINK` require `%s` at the identifier position. For example, change `https://medvik.cz/link/` to `https://medvik.cz/link/%s`. |
| `[appconf]` site settings | Applicable theme, refresh, logout, normalization, cache, session, and `GCSP` settings | Review `SERVER_NAME`, public prefix, HTTPS, cookies, CSRF, and `USE_PROP_LISTS` against the new deployment. Exports use `instance/_data/out/`; move retained old exports there if needed. |
| `[flowconf]` | `ROLES`, `DESC_NOTES`, `TRX_NOTES` | Keep the workflow used by the imported users and audit records. |
| `[worker]` | Applicable `API_SCOPE` and `API_TOKEN_MAX_AGE` | Set the new `WORKER_HOST`. Set `API_STATUS = private` explicitly. |
| Private configuration | Applicable database credentials and worker basic-authentication settings | Create `conf/cred/mtw.secrets.ini` from the new `mtw.secrets.example.ini`. Move private values out of the main INI. Set both `API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD`, or leave both unset. |
| `conf/pid_counter.json` | Original file, if present in this transfer set | If present, copy it unchanged before initialization or startup. |
| Customized resources | Reviewed normalization tables, language tree files, and other site resources | Apply customizations to the new resources. Keep required files for `TARGET_LANG`. |
| `[management]`, `[rdf]`, assembler, and deployment settings | Record old values for recovery | Select new tool paths, storage, backup paths, and endpoints. Use unused triplestore and text index paths. |

Copy namespace values exactly, including their trailing `/` or `#` characters.
If an old value was omitted, determine its effective old default and record it
explicitly when the new default differs. A changed endpoint does not change RDF
identifiers. Keep a versioned `SOURCE_NS` matched to the imported data's year.

For complete Docker, Compose supplies the internal Fuseki and worker addresses,
SQLite selection, and several session and security settings. Review those overrides
as well as the INI. Use the [HTTPS guide](reverse-proxy.md) for production.
See [CLI configuration precedence](cli.md#select-configuration) for supported overrides.

## 4. Restore, migrate, and check

1. Follow the selected destination procedure from step 1 above.
2. Make a separate SQLite transfer copy. Keep the original backup unchanged.
3. Validate the transfer copy with `mtw database migrate`.
4. Apply `mtw database migrate --upgrade` to the copy only after validation succeeds.
5. Restore the migrated SQLite copy and complete RDF dump into unused destinations.
   Copy the original counter and apply the destination's administrator-key procedure.
6. Validate the restored instance before starting the new services.
7. Complete [post-operation validation](operations.md#validate-before-enabling-writes).
8. Compare users, audit history, translated labels and notes, custom concept identifiers,
   search results, and required exports with the old installation.
9. Confirm the year, language, namespaces, and workflow settings against the transfer record.
10. Enable writes only after the checks pass. Take a new full backup of the migrated installation.

If the old installation resumes writes after a rehearsal, collect a fresh transfer
set for the production switch. Keep the old storage until acceptance is complete.
