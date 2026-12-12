# Upgrade the old Docker installation from MTW 1.7.* to MTW 1.8.*

Use matching application and Compose revisions.
For a native Windows installation, use [the legacy Windows upgrade guide](windows-legacy-upgrade.md).
After startup, complete [post-operation validation](operations.md#validate-before-enabling-writes)
before allowing editorial changes.

This checklist defines the required upgrade workflow from
[MTW-MeSH-Docker](https://github.com/Inserm-IST/MTW-MeSH-Docker)
to the new complete Docker installation.
It uses a SQLite backup and a full Fuseki dataset backup in `*.nq.gz` format.
Set new administrator credentials and application keys in the new installation.

## Prerequisite

Keep the original `pid_counter.json`. If it is unavailable, stop and review
counter recovery before upgrading. This checklist does not cover that case.

## Upgrade steps checklist

1. [ ] Stop changes in the old MTW 1.7.7 installation.
    Create backup of SQLite database and backup the complete mesh dataset.
    Use the Fuseki dataset backup in `*.nq.gz` format.
2. [ ] Stop the old Docker stack after the backups completion.
3. [ ] Obtain the new MTW 1.8.0 Docker image and its matching Compose configuration.
    Use the new installation directory and new storage volumes.
4. [ ] Prepare the new host instance and its import directories.
    Follow [Complete installation](docker.md#complete-installation) for preparation only.
    Keep the application stopped.
5. [ ] Put the SQLite backup in `instance/_data/imports/db/`.
    Put the full Fuseki `*.nq.gz` backup in `instance/_data/imports/rdf/`.
    These paths use the default `MTW_INSTANCE_DIR` and `MTW_INPUT_DIR` settings.
6. [ ] Configure the new `instance/conf/mtw.ini` to match the imported data.
    Preserve the target year, year history, target language, namespaces, and workflow settings.
    Copy the matching `pid_counter.json` to `instance/conf/pid_counter.json`.
    Create `instance/conf/cred/mtw.secrets.ini` from the new installation's
    `instance/conf/cred/mtw.secrets.example.ini` template.
    Move applicable private settings from the legacy configuration into the new file.
    Put optional worker basic-authentication credentials in `[worker]`.
    If used, set both `API_AUTH_BASIC_USER` and `API_AUTH_BASIC_PWD`.
    Otherwise, leave both unset.
    Remove migrated private settings from the new `instance/conf/mtw.ini`.
    If the counter is unavailable, stop and review counter recovery before continuing.
    Set `[appconf] TIMEZONE` to the timezone used for historical database timestamps.
    Use an explicit IANA timezone instead of relying on the container timezone.
7. [ ] Import SQLite into the new live SQLite volume.
    Do not initialize an empty replacement database.
    Run this command from the new Compose directory with services stopped.
    Replace `mtw.bak` with the imported SQLite backup filename.

    ```text
    docker compose -f compose.install.yaml run --rm --no-deps mtw instance restore-sqlite --database /input/db/mtw.bak
    ```

8. [ ] Import the full Fuseki `*.nq.gz` dataset into the new RDF volume.
    Run this command from the new Compose directory with services stopped.
    Use an empty RDF volume.
    Replace `mesh-backup.nq.gz` with the imported backup filename.

    ```text
    docker compose -f compose.install.yaml run --rm --no-deps mtw rdf restore --backup /input/rdf/mesh-backup.nq.gz
    ```

9. [ ] Create new administrator credentials.
    Run this command from the new Compose directory with services stopped.
    Enter the new administrator password at the prompt.
    This explicit operation replaces the administrator and worker keys.

    ```text
    docker compose -f compose.install.yaml run --rm --no-deps mtw instance set-admin --login admin
    ```

10. [ ] Validate the historical SQLite database and apply the required UTC migration.
    Follow [UTC database migration](database.md#utc-database-migration).

    ```text
    docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate
    docker compose -f compose.install.yaml run --rm --no-deps mtw database migrate --upgrade --vacuum
    ```
    Keep the MTW app and worker stopped until migration succeeds.
11. [ ] Start Fuseki, the worker, and the MTW app.
    Log in with the new administrator credentials.
