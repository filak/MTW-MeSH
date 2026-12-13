# Move legacy data to MTW 1.8.0

Use this checklist for MTW 1.7.x data from Windows or the legacy Docker stack.
Keep the existing MeSH year during the move. Validate the migrated installation
before starting an annual MeSH update.

## 1. Select the destination procedure

| Destination | Procedure after collecting the data below |
| --- | --- |
| Native Windows with SQLite | [Windows upgrade, step 3](windows-legacy-upgrade.md#3-prepare-the-new-package-and-configuration) |
| Complete Docker installation with SQLite | [Docker upgrade, step 2](docker-legacy-upgrade.md#2-prepare-the-new-installation) |

The transfer files are the same for both destinations. A Windows source can move
to Docker. A Docker source can move to Windows. Use the source backup instructions
first, then the destination restore instructions.

For MSSQL or PostgreSQL, use a backend-native backup and restore into a separate
database. Keep the same backend. These SQLite procedures do not convert data.
Review [database migration limits](database.md#utc-database-migration) before proceeding.

## 2. Collect one matching transfer set

Block public changes. Stop the old MTW app, worker, scheduled jobs, and external
writers. Leave Fuseki running only until its dataset backup finishes.
Keep all writers stopped until the transfer set is complete.

Create a new private directory for each transfer attempt. Collect these files:

| File or record | Required content |
| --- | --- |
| `db/management.bak` | Complete SQLite backup with users, audit history, and management state |
| `rdf/mesh-full.nq.gz` | Complete Fuseki dataset, including all graphs and translations |
| `instance/` | Copy of the old instance, including all selected INI files, `conf/pid_counter.json` if present, administrator keys, private settings, and customized resources |
| Deployment record | Service arguments, environment overrides, ports, prefix, proxy settings, Fuseki assembler and storage paths, historical timezone, and application version |

If the original installation has `pid_counter.json`, keep it unchanged.
The file is optional in the original installation. Its absence alone does not
require counter recovery. Do not replace an existing counter with an empty file.
Retain the old administrator key file, `conf/mtw-admin.tmp`, in the transfer set.
Windows restoration preserves it. The legacy Docker procedure explicitly creates
new administrator credentials and application keys.

Protect the transfer set as private data. It contains credentials and user data.
Keep it outside the new live instance. Retain the old installation and storage.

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
request until the task finishes successfully. Do not stop Fuseki during the backup.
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

A translation export does not replace this backup. Keep the full N-Quads file
for `mtw rdf restore`. Do not pass it through the N-Triples splitter.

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
