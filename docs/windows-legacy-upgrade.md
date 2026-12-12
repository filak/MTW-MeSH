# Upgrade a legacy Windows installation

Use this procedure to upgrade a native Windows MTW 1.7.7 installation with SQLite.
First upgrade the application with the existing MeSH year. Validate that upgrade.
Then perform the annual MeSH update. Keep the original installation for rollback.
For the old Docker installation, use [the Docker upgrade checklist](docker-legacy-upgrade.md).

This procedure does not transfer a server database to SQLite or PostgreSQL.
For an existing MSSQL database, use a backend-native backup and restore, then
follow [UTC migration](database.md#utc-database-migration). Do not use the SQLite
restore commands below for a server database.

## 1. Record paths and prepare the maintenance window

Record the old service names, executable paths, startup directories, arguments,
service accounts, ports, prefix, selected INI, database filename, Java/Jena versions,
Fuseki base directory, and proxy settings. Record the current MeSH year, source
namespace, target namespace, and target language.

For an old Fuseki service that launches Java directly, also record the JAR path,
startup directory, `--localhost` argument, and any `-Xmx` heap setting.
Use the reviewed memory allocation when configuring the new service's
[native Java options](rdf.md#native-java-memory). Retain the old service definition
and old RDF storage for rollback.

The examples use these paths. Replace them with your paths before running commands.

| Item | Example |
| --- | --- |
| Old package | `C:\Programs\MTW-old` |
| Old selected INI | `C:\Programs\MTW-old\instance\conf\mtw.ini` |
| Old Fuseki base | `D:\Fuseki-old` |
| New package | `C:\Programs\MTW-new` |
| Legacy backup set | `D:\MTW\upgrade-backup` |
| Restored RDF | `D:\MTW\rdf-upgraded` |
| New backup parent | `D:\MTW\backups` |
| Annual replacement RDF | `D:\MTW\rdf-2027` |

The annual examples change 2026 to 2027. Use your actual years and input files.
Do not change the year during the application upgrade.
Create the private backup directory before copying files into it. Use a new
backup set for each rehearsal or production attempt.

Rehearse the procedure on copies before production use. If the old installation
resumes writes after a rehearsal backup, take fresh matching backups and repeat
the procedure into unused destinations for the production switch.

Complete the [editorial readiness checks](https://github.com/filak/MTW-MeSH/wiki/Translation-and-approval-workflow#check-publication-readiness).
Generate the required publication exports. Put the public site into maintenance
mode. Stop the old MTW app, worker, scheduled jobs, and other writers.
Leave old Fuseki running only until its backup completes.

## 2. Back up the legacy installation

### RDF backup

In the old Fuseki administration UI, select the existing dataset, normally `mesh`.
Start its backup operation. Wait for the backup task to finish successfully.
The full backup is a gzip-compressed N-Quads file in the server's `backups/`
directory. Copy the completed file to `D:\MTW\upgrade-backup\mesh-full.nq.gz`.
Check that it is nonempty. Do not copy a temporary or still-growing file.
See [Fuseki backup and task status](https://jena.apache.org/documentation/fuseki2/fuseki-server-protocol.html#backup).

If the UI is unavailable but the same administration interface is enabled, use
its backup endpoint from an authorized administration session:

```powershell
$backupTask = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:3030/$/backup/mesh'
Invoke-RestMethod -Uri ('http://127.0.0.1:3030/$/tasks/' + $backupTask.taskId)
```

Use the old server's actual address and dataset name. Supply its required
authentication through your administration client. Repeat the status request
until the task has finished and reports success. Then copy the completed file.
Do not stop Fuseki while its backup is running.

If neither administration method is available, stop Fuseki. For a confirmed TDB2
store, use the matching old Jena distribution and its existing Java environment:

```powershell
& 'C:\Programs\apache-jena-old\bat\tdb2_tdbbackup.bat' '--loc=D:\Fuseki-old\databases\mesh'
```

Use the actual old store location from its assembler. Copy the completed `.nq.gz`
file from that store's `Backups/` directory to the backup set as `mesh-full.nq.gz`.
Check that the command succeeded and the file belongs to this maintenance window.
Do not use TDB2 tools on a TDB1 store. For that case, obtain a compatible full
export before continuing. See [Jena backup](https://jena.apache.org/documentation/tdb2/tdb2_admin.html#backup)
and [Windows command names](https://jena.apache.org/documentation/tdb2/tdb2_cmds.html).

### Management database and installation files

After the RDF backup completes, stop old Fuseki. Keep all writers stopped.
Copy the old package and Fuseki configuration into the backup set. Include
`instance/conf/mtw-admin.tmp`, the original `instance/conf/pid_counter.json`, all
selected INI files, private settings, site-specific resources, and service/proxy
settings. Protect the backup directory with Windows ACLs.

Install the matching new management CLI as described in
[CLI installation](cli.md#install-with-pip). With all old writers stopped, create
the SQLite backup using the old installation's actual selected INI:

```text
mtw instance backup-sqlite --instance-dir C:/Programs/MTW-old/instance --config C:/Programs/MTW-old/instance/conf/mtw.ini --backup-dir D:/MTW/upgrade-backup --name management.bak
```

Use an unused backup destination. Confirm the selected INI names the old database.
The SQLite file is written to `D:\MTW\upgrade-backup\db\management.bak`.
Do not use `mtw backup` or `mtw rdf backup-rdf` directly on unmanaged legacy RDF
storage. Keep both `management.bak` and the complete RDF dump from the same
maintenance window. A translation-only export is not a full RDF backup.

If the original counter or administrator key file is missing, stop. Recover the
matching original file before continuing. Do not generate an empty counter or
reset administrator credentials as part of this procedure.

## 3. Prepare the new package and configuration

Unpack the selected Windows distribution into the unused new package directory.
Keep its executables, static files, templates, and resources together. Do not
overwrite the old installation. Do not copy the old live database into the package.

Install the native prerequisites from [RDF prerequisites](rdf.md#prerequisites).
Use a management CLI installation from the same release as the Windows package.
Activate its Python environment. Run the remaining management commands from
`C:\Programs\MTW-new` in the same PowerShell session.
Do not use environment overrides that select the old instance, configuration,
database, or storage. The commands below use the new package's `instance/`
directory and its single main INI, `instance/conf/mtw.ini`.

Copy the new package's `instance/conf/mtw-dist.ini` to `instance/conf/mtw.ini`.
Start with the new defaults and transfer the old installation's settings:

| Main INI section | Values to preserve or review |
| --- | --- |
| `[appconf]` | Preserve `TARGET_YEAR`, `PREV_YEAR_DEF`, `PREV_YEARS`, `CREATED_AFTER`, and `REVISED_AFTER` for the existing data. Select `DATABASE_TYPE = sqlite` and the intended `SQLITE_DB` filename. Remove a legacy `DATABASE_NAME` entry so that it cannot select a conflicting file. Set `TIMEZONE` to the historical database timezone. Review `SERVER_NAME`, export settings, `CACHING`, and `SESSIONS`. Keep production CSRF and secure-cookie settings enabled. |
| `[sparqlconf]` | Preserve `TARGET_LANG`, `TARGET_NS`, `SOURCE_NS`, and any custom vocabulary namespaces. Point `SPARQL_HOST` and `SPARQL_DATASET` to the new service. |
| `[flowconf]` | Preserve the configured roles, descriptor note fields, and translation note fields. |
| `[worker]` | Set `WORKER_HOST` to the new worker address. Set `API_STATUS = private` explicitly. Preserve applicable scope, timeout, and token-age settings. |

Review any remaining site-specific settings against the new defaults.
Keep the current year and namespaces unchanged at this stage.
Use the same main INI for the app and worker.
For the default new ports, use `WORKER_HOST = http://127.0.0.1:5903/` and
`SPARQL_HOST = http://127.0.0.1:3030/` with `SPARQL_DATASET = mesh`.

Create `instance/conf/cred/mtw.secrets.ini` from the
[private settings template](../instance/conf/cred/mtw.secrets.example.ini).
If the old worker uses basic authentication, move `API_AUTH_BASIC_USER` and
`API_AUTH_BASIC_PWD` into its `[worker]` section. Set both or leave both unset.
Remove these private values from the new main INI.
Copy the original administrator key file and counter from the backup to the same
relative paths in the new instance. Do not run `set-mtw-admin.exe`.

Add the native tool and storage paths to the new main INI:

```ini
[management]
JENA_HOME = C:/Programs/apache-jena-5.6.0
FUSEKI_JAR = C:/Programs/apache-jena-fuseki-5.6.0/fuseki-server.jar
JAVA = C:/Programs/Java/jdk-21/bin/java.exe
DATA_DIR = D:/MTW/rdf-upgraded
BACKUP_DIR = D:/MTW/backups
```

Use actual tool paths and unused RDF storage. Keep the new package's current
resource files. Transfer identified site-specific resource customizations without
replacing new packaged files with old versions. Check that the selected target
language has its required tree configuration.

## 4. Restore and migrate without changing the MeSH year

Confirm that the selected destination SQLite file does not exist. Keep all old
and new application services stopped. Restore the legacy backups:

```text
mtw instance restore-sqlite --database D:/MTW/upgrade-backup/db/management.bak
mtw rdf restore --backup D:/MTW/upgrade-backup/mesh-full.nq.gz
```

Restore the complete N-Quads dump directly. Do not pass it to `mesh-nt2trx`.
If RDF preparation fails, keep the old data and select another unused RDF
directory before retrying.

Verify `[appconf] TIMEZONE` before the database migration. It must describe the
timezone of the historical timestamps, for example `Europe/Prague`.
Validate first. Apply only after validation succeeds:

```text
mtw database migrate
mtw database migrate --upgrade --vacuum
```

Keep the reported `.pre-utc-*.bak` file. Do not bypass migration with
`alembic stamp`. See [UTC migration](database.md#utc-database-migration) for
validation failures and rollback requirements.

Prepare missing runtime resources and validate the restored instance:

```text
mtw instance prepare
mtw instance init
```

The restored database, original counter, and original keys must remain present.
Do not run `init-database.exe` or `mtw database init` on the restored database.

## 5. Validate the application upgrade

Configure new Windows services using [Windows service setup](windows.md#install-windows-services).
Use distinct service names so that the old definitions remain available.
Set their startup directory to the new package directory. Use
`--config conf/mtw.ini` in both packaged app and worker arguments.
For Fuseki, use the matching Python environment's `mtw.exe` with:

```text
rdf serve --instance-dir C:/Programs/MTW-new/instance --config C:/Programs/MTW-new/instance/conf/mtw.ini
```

Keep its RDF path in the main INI rather than a separate service argument.
Give the service accounts the required access to the new instance, RDF storage,
and backup paths. Keep the old services stopped and prevent their automatic
restart during the switch.

Start new Fuseki, then the worker, then the app. Review the proxy backend port,
prefix, public hostname, and [HTTPS settings](reverse-proxy.md).
Keep public writes blocked while checking the new installation.

Complete [post-operation validation](operations.md#validate-before-enabling-writes).
Compare users, audit history, custom concepts, translated records, and exports
with the old installation. Confirm that the MeSH year and namespaces are unchanged.
Resolve upgrade problems before starting the annual update.

If the annual update will run immediately, keep the site in maintenance mode.
If it will run later, enable writes only after the upgrade checks pass and take
a fresh backup at the next maintenance window.

## 6. Perform the annual MeSH update

Complete the [annual change-report review](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates#umls-data-exports)
and review the [translation priorities](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates#translation-strategy).
Use the repository instructions below for service and storage changes.
Prepare the new English RDF input, including reviewed inactive records where
required. See [source input preparation](rdf.md#prepare-optional-source-and-translation-inputs).
Match its source namespace to the configured data model.

Follow the maintained [annual RDF update procedure](rdf.md#annual-update).
Use the [native backup procedure](operations.md#back-up-a-native-installation)
to take a fresh full backup of the upgraded installation before changing the year.
The upgraded RDF is now prepared storage; the legacy backup restrictions no
longer prevent using `mtw backup` for that installation.

Replace the generic procedure's example paths with these values:

| Annual procedure setting | Value for this upgrade example |
| --- | --- |
| `--instance-dir` | `C:/Programs/MTW-new/instance` |
| `--config` | `C:/Programs/MTW-new/instance/conf/mtw.ini` |
| Current RDF directory | `D:/MTW/rdf-upgraded` |
| Backup parent | `D:/MTW/backups` |
| Full backup name | `before-update`, or another unused name |
| Translation input | `D:/MTW/backups/sets/before-update/translation.nt.gz` |
| New English input | `D:/MTW/imports/mesh2027.nt.gz`, or the reviewed complete source input |
| New RDF directory | `D:/MTW/rdf-2027` |
| Target year | `2027` |

Supply the instance and main INI above in every annual management command.
The translation input must come from the fresh upgraded backup, not from an
earlier rehearsal. The bundle export covers MTW translation predicates in the
default graph. If additional predicates or named graphs must be retained, obtain
a reviewed translation export before updating. See [CLI input limits](cli.md#commands).
Do not pass a full `.nq.gz` backup to the N-Triples splitter.

When switching datasets, update `[management] DATA_DIR` in this same main INI.
Keep the previous RDF directory and matching backup set. Do not delete the
previous store or index. Finish the annual procedure's data and editorial checks
before enabling writes.

## 7. Roll back if validation fails

If the application upgrade fails before new writes, stop and disable the new
services. Restore the recorded old service and proxy settings. Start the untouched
old Fuseki, worker, and app. Keep the failed upgrade's data and logs for review.

If the annual update fails, restore the matching pre-update instance, management
database, and RDF snapshot into unused destinations. Do not switch only the RDF
path: the configuration year and management state must match the restored snapshot.
Follow [rollback and recovery](operations.md#rollback).

If new writes occurred, preserve the current state and review those edits before
restoring an older snapshot. Keep the original backups and installation until
the upgrade and annual update have both passed validation.
