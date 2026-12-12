# Upgrade the old Docker installation from MTW 1.7.* to MTW 1.8.*

This checklist defines the required upgrade workflow from
[MTW-MeSH-Docker](https://github.com/Inserm-IST/MTW-MeSH-Docker)
to the new complete Docker installation.
It uses a SQLite backup and a full Fuseki dataset backup in `*.nt.gz` format.
Set new administrator credentials and application keys in the new installation.

## Implementation status

Use `app-tools restore-sqlite` for SQLite and `rdf-tools restore` for RDF.
Copying files into the import directories does not restore them automatically.

Step 9 creates new administrator credentials and keys before startup.
Safe concept identifier allocation from imported data without the old counter
file still requires implementation and verification.
The checklist does not yet provide a complete upgrade procedure for that case.

## Upgrade steps checklist

1. [ ] Stop changes in the old MTW 1.7.7 installation.
    Create backup of SQLite database and backup the complete mesh dataset.
    Use the Fuseki dataset backup in `*.nt.gz` format.
2. [ ] Stop the old Docker stack after the backups completion.
3. [ ] Obtain the new MTW 1.8.0 Docker image and its matching Compose configuration.
    Use the new installation directory and new storage volumes.
4. [ ] Prepare the new host instance and its import directories.
    Follow [Complete installation](docker.md#complete-installation) for preparation only.
    Keep the application stopped.
5. [ ] Put the SQLite backup in `instance/_data/imports/db/`.
    Put the full Fuseki `*.nt.gz` backup in `instance/_data/imports/rdf/`.
    These paths use the default `MTW_INSTANCE_DIR` and `MTW_INPUT_DIR` settings.
6. [ ] Configure the new `instance/conf/mtw.ini` to match the imported data.
    Preserve the target year, year history, target language, namespaces, and workflow settings.
    Set `[appconf] TIMEZONE` to the timezone used for historical database timestamps.
    Use an explicit IANA timezone instead of relying on the container timezone.
7. [ ] Import SQLite into the new live SQLite volume.
    Check SQLite integrity.
    Preserve users, password hashes, audit records, and identifiers.
    Do not initialize an empty replacement database.
    Run this command from the new Compose directory with services stopped.
    Replace `mtw.bak` with the imported SQLite backup filename.

    ```text
    docker compose -f compose.install.yaml run --rm app-tools restore-sqlite --database /input/db/mtw.bak
    ```

    The command checks source and restored SQLite integrity.
    It refuses an existing live `mtw.db` file.
    It sets file ownership for the configured Docker runtime user.
    It does not initialize or migrate the database.
8. [ ] Import the full Fuseki `*.nt.gz` dataset into the new RDF volume.
    Rebuild the text index.
    Preserve the dataset year and translation identifiers.
    Run this command from the new Compose directory with services stopped.
    Use an empty RDF volume.
    Replace `mesh-backup.nt.gz` with the imported backup filename.

    ```text
    docker compose -f compose.install.yaml run --rm rdf-tools restore --backup /input/rdf/mesh-backup.nt.gz
    ```

9. [ ] Create new administrator credentials.
    Run this command from the new Compose directory with services stopped.
    Replace `NEW_PASSWORD` with the new administrator password.

    ```text
    docker compose -f compose.install.yaml run --rm --entrypoint python app-tools src/set-mtw-admin.py --login admin --pwd "NEW_PASSWORD"
    ```

10. [ ] Validate the historical SQLite database and apply the required UTC migration.
    Follow [UTC database migration](database.md#utc-database-migration).
    Keep the MTW app and worker stopped until migration succeeds.
11. [ ] Start Fuseki, the worker, and the MTW app.
    Log in with the new administrator credentials.
