# Maintenance and recovery

Use this guide for native installations.
For container commands, use [complete Docker backup and restore](docker.md#back-up-and-restore-the-complete-installation)
or [host development operations](docker-development.md).
Use the [management CLI reference](cli.md) for options and input limits.

## Set the new-translation start date

In the selected `conf/mtw.ini`, set the English MeSH update date:

```ini
[appconf]
NEW_AFTER = 2026-12-13
```

Use the `YYYY-MM-DD` format. New translation listings include additions from
midnight UTC on this date. The MeSH year filter also applies.
If the value is absent or empty, the listings have no date limit.
This setting does not change the statistics.
Restart the MTW app after a change.

## Before maintenance

Record the application version, selected INI, instance directory, database backend,
RDF directory, Java/Jena paths, service arguments, and proxy configuration.
Use the same settings for each command in the procedure.
The examples use the management CLI with `C:/MTW/instance`.
For Windows packages, select the package instance and add the absolute path to
`instance/conf/mtw.ini` with `--config`. See [Windows deployment](windows.md).

Stop the app, worker, administration scripts, and external writers before offline
maintenance. Stop Fuseki before reading its TDB files. Use local storage.
Prevent user writes until validation is complete.

## Back up a native installation

For SQLite installations with RDF prepared by the management CLI:

1. Stop all writers and Fuseki.
2. Select the live RDF directory and an unused backup name:

   ```text
   mtw backup --instance-dir C:/MTW/instance --fuseki-base D:/MTW/rdf-2026 --backup-dir D:/MTW/backups --name before-update
   ```

3. Keep `D:/MTW/backups/sets/before-update/` private. Retain the complete directory.
4. Rehearse restore into unused instance, database, and RDF storage before a
   production upgrade. Check the restored installation's data and login.
5. If maintenance is postponed, restart Fuseki, the worker, and the app.

The bundle includes SQLite, the RDF dump, translation RDF, instance configuration,
resources, administrator and worker keys, the counter, and checksums.
Keep the matching application package/source and proxy configuration separately.
Back up any additional operational files that are outside the instance.

For separate SQLite and RDF backups, with the same services stopped:

```text
mtw instance backup-sqlite --instance-dir C:/MTW/instance --backup-dir D:/MTW/backups --name before-update.bak
mtw rdf backup --instance-dir C:/MTW/instance --fuseki-base D:/MTW/rdf-2026 --backup-dir D:/MTW/backups --name before-update.nq.gz
```

Keep matching instance configuration, resources, private settings,
`conf/mtw-admin.tmp`, and `conf/pid_counter.json` (if present) with these separate files.
Do not treat a translation-only export as a complete backup.

For MSSQL or PostgreSQL, use the backend's native backup and restore tools.
Keep all writers stopped while taking the matching database, RDF, and instance
snapshots. The portable `mtw backup` bundle supports SQLite only.
Check native database backups by restoring to a separate database.

For legacy Jena storage without management CLI preparation metadata, export a full
RDF dump with the compatible legacy Jena/Fuseki tools. Keep the original data.
Use that dump as input to the new restore procedure. Do not copy raw TDB files
between Jena versions or expect `mtw backup` to adopt an unprepared legacy triplestore.

## Restore a native installation

Keep the current installation stopped. Use an unused instance and RDF directory.
Do not run `instance prepare` before bundle restore.
The example assumes the same default SQLite filename as the backup.

```text
mtw instance restore --instance-dir C:/MTW/restored-instance --bundle D:/MTW/backups/sets/before-update
```

Review the restored `conf/mtw.ini` before continuing. Correct deployment paths,
service endpoints, and the public hostname. Keep language, target namespace,
counter, and keys consistent with the restored data. For a different SQLite
filename, select it explicitly with `--set appconf.SQLITE_DB=NAME` during restore
and retain that selection in the destination configuration.

Restore RDF separately:

```text
mtw rdf restore --instance-dir C:/MTW/restored-instance --fuseki-base D:/MTW/rdf-restored --backup D:/MTW/backups/sets/before-update/fuseki.nq.gz
```

For historical databases, follow [UTC migration](database.md#utc-database-migration)
before app startup. Validate the restored installation after migration:

```text
mtw instance prepare --instance-dir C:/MTW/restored-instance
mtw instance init --instance-dir C:/MTW/restored-instance
```

Review each service's instance, configuration, and RDF path before switching it.
Start Fuseki, then the worker, then the app.
Complete [validation](#validate-before-enabling-writes) before enabling writes.

For separate legacy files, first copy the source INI to
`NEW-INSTANCE/conf/restore.ini`. Use that copy with
`instance restore --database FILE --config NEW-INSTANCE/conf/restore.ini
--admin FILE --counter FILE`. Keep selecting this INI in subsequent commands.
The explicit restore command uses `--config` as both its source and output path.
Do not pass the original backup INI. Use a new instance and copy matching private
settings into its `conf/cred/`.
See [CLI restore details](cli.md#commands).
For server databases, restore with native backend tools and configure the new
database name. Do not use the SQLite bundle procedure.

## Upgrade an installation

For the old Docker stack, use [the legacy Docker upgrade checklist](docker-legacy-upgrade.md).
For native Windows 1.7.7 with SQLite, use [the legacy Windows upgrade guide](windows-legacy-upgrade.md).
It covers the old backup format, configuration transfer, migration, and annual
update handoff. For other native upgrades, use this general checklist:

1. Record the old version and configuration. Resolve pending editorial work
   before the maintenance window.
2. Stop writers. Take and verify matching database, RDF, instance, keys, and
   counter backups. Keep the old binaries/source and Jena tools.
3. Install the selected release in a separate directory. Keep matching templates, static files,
   runtime dependencies, and tools together. Do not run a build against a live
   distribution directory.
4. Restore the backups to unused destinations. Do not initialize a replacement
   database. If `pid_counter.json` exists, keep it unchanged.
   Do not replace an existing counter with an empty file.
5. Review the new public settings. Move applicable private values into
   `conf/cred/mtw.secrets.ini`. Set `[worker] API_STATUS = private` explicitly.
   Keep existing keys unless a reviewed upgrade procedure requires replacement.
6. Set `[appconf] TIMEZONE` to the historical database timezone. Validate and apply
   the [required UTC migration](database.md#utc-database-migration). Keep writers stopped.
7. Prepare and validate restored instance resources as described above.
   Review service accounts, paths, ports, prefix, and proxy configuration.
8. Start the new services and complete the validation checklist. Enable writes
   only after the data and editorial checks pass.

For a Jena upgrade, export with the compatible old tools and restore with the
matching new tools into unused RDF storage. Rebuild through `mtw rdf restore`.
Retain the old triplestore and matching backups until validation is complete.

## Validate before enabling writes

Check service health and confirm the selected year, language, namespaces, and
database. Check administrator and normal user login through the production proxy.
Check tree browsing, English and translated search, custom concepts, audit
history, users, statistics, and representative exports.

After annual updates, review `missing-source.tsv`, inactive and deleted records,
translation coverage, and the editorial team's change reports.
Confirm that the app and worker use the same instance and authentication keys.
Check that exports appear in `instance/_data/out/`.
Keep a record of validation and the snapshot used for rollback.

## Rollback

Stop writers and all affected services. Restore the matching instance,
management database, RDF, and application version into unused destinations.
Switch service paths only after validation.
If writes occurred after the upgrade, preserve the current state and review how
to retain those edits before restoring an older snapshot.
Do not combine a previous triplestore with a newer management database or counter.
Historical UTC migration has no automatic downgrade.

## Troubleshooting

All web processes that review the same proposals must share the same temporary
directory. If a review returns HTTP 409, reload the page and check the decision.
If the conflict persists after an unexpected shutdown, stop all web processes
before you remove a stale `_proposal_<apid>.lock` file. Check the RDF data and
the audit history before you retry the decision.

If automatic rollback is cancelled, review the current RDF data and the audit
history. The proposal stays pending. Older records can lack a verified copy of
the previous value. Review these records manually. If an edit remains blocked
after a shutdown, stop all web processes before removing a stale
`_concept_<hash>.lock` file.

| Symptom | Check or action |
| --- | --- |
| Configuration validation fails | Check the selected instance and INI. Use absolute paths in services. Check year history, language, namespace, and required workflow settings. |
| App refuses database startup | Check the configured database and migration state. Restore a missing database. Do not initialize an empty replacement. |
| App exits during startup | Check the failing service and attempt count in the log. Verify the app can reach the configured worker and Fuseki URLs. See [server options](cli.md#server-options). |
| Worker returns 403 | Check `API_STATUS`, matching keys, and optional basic-authentication values in both processes. Keep the worker's `--relax` option disabled. |
| Login fails or redirects repeat | Check public hostname, prefix, HTTPS, cookies, and forwarded headers in the proxy guide. |
| Search fails after RDF loading | Check the selected RDF directory and prepared index. Review preparation output and the source namespace. |
| RDF preparation failed | Retain logs and inputs. Select another unused RDF directory before retrying. Do not mark the failed directory ready. |
| Maintenance reports an active lock | Stop all relevant processes, including legacy launchers and external writers. Do not delete persistent OS lock files. |
| `_lockdb.lock` remains after a crash | Confirm that no writer or maintenance operation is active before removing the maintenance flag. Never remove an active lock. |
| SQLite compaction fails after migration | The migration remains applied. Review the failure separately or restore matching backups for rollback. |

See [the CLI reference](cli.md#database-upgrades-and-recovery) for exit codes and
command-specific limitations. Normal logs go to stdout and stderr. The app,
worker, and management CLI also write rotating logs under `instance/logs` as
`mtw_server.log`, `mtw_worker.log`, and `mtw_cli.log`. Inspect the service
manager's captured output for native services and Compose logs for containers.
