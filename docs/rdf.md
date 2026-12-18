# Native RDF tasks

These procedures use the management CLI. For containers, follow
[complete Docker operations](docker.md) or
[Fuseki for host development](docker-development.md).
For dataset choices, see [Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).

## Prerequisites

Complete [CLI installation and runtime prerequisites](cli.md) for your environment.
Get Jena and Fuseki distributions from [Apache Jena](https://jena.apache.org/download/).
Keep the Jena command distribution and the Fuseki server distribution separate.
Keep the full Jena distribution, including its `lib/` directory.

Use `MTW_INSTANCE_DIR` to select the instance directory. The CLI default is
`./instance`. Optionally set `MTW_DATA_DIR` to select a separate data directory,
such as `/instance_data`. Its default is `MTW_INSTANCE_DIR/_data`.
In the examples, replace these names with the selected absolute paths.
Use the same environment settings for management commands, tools, the app,
and the worker. See [CLI configuration](cli.md#configuration-paths-and-overrides).
Replace input, backup, and storage paths as needed.
Run native commands with the same configuration and storage settings.
Use [CLI configuration](cli.md#select-configuration) to select the main INI,
Java runtime, Jena and Fuseki distributions, runtime base, and assembler.
Keep RDF storage on a local disk. Prevent external access to the Fuseki port
with host firewall rules.
Do not expose an unauthenticated SPARQL update endpoint publicly.

For a new Python installation, prepare the instance:

```text
mtw instance prepare --instance-dir MTW_INSTANCE_DIR
```

Review `MTW_INSTANCE_DIR/conf/mtw.ini`. Keep `[appconf] TARGET_YEAR`, its year
history, and `[sparqlconf] TARGET_LANG`, `SOURCE_NS`, and `TARGET_NS` consistent
with the selected data. Set `[worker] API_STATUS = private` explicitly.
Do not run preparation before restoring a full backup into an unused instance.

Check the assembler against the requirements in
[CLI configuration](cli.md#select-configuration).
If the instance's assembler is missing, run `mtw instance prepare` for that instance.
If you use a reviewed custom assembler, preserve the MTW search fields and analyzers.

### Native Java memory

Select a heap limit for the dataset and available host memory. Leave memory for
the MTW app, worker, operating system, and other processes.
For example, set `JDK_JAVA_OPTIONS` to `-Xmx8g` for an 8 GiB maximum heap.

Set this before starting native RDF preparation or serving. Retain any other
required Java options when setting the value. The setting applies to Java
processes launched with that environment; restart an existing process to apply a change.
See the Java reference for [JDK_JAVA_OPTIONS and heap options](https://docs.oracle.com/en/java/javase/21/docs/specs/man/java.html).

For a service, set the value in its service environment. The 8 GiB value is
an example, not a required allocation. Use your deployment guide for environment
configuration.

## Initial load

Use this procedure for a new English-only dataset. Download the selected official
RDF file into your input directory. N-Triples, Turtle, and N-Quads are accepted.
Plain and gzip-compressed
files are supported. See [RDF input formats](cli.md#rdf-input-formats).
Check its year and source namespace.
For translated input, use [Load English and translation data](#load-english-and-translation-data).

1. Stop the app, worker, and any Fuseki process using the selected storage.
2. Select an unused RDF directory. Keep previous storage for rollback.
3. Validate the selected instance configuration:

   ```text
   mtw instance validate --instance-dir MTW_INSTANCE_DIR
   ```

4. Load the input:

   ```text
   mtw rdf clean --instance-dir MTW_INSTANCE_DIR --fuseki-base MTW_DATA_DIR/rdf-2026 --target-year 2026 --mesh MTW_DATA_DIR/imports/rdf/mesh.nt.gz
   ```

5. Continue with [Serve and check](#serve-and-check).

## Prepare optional source and translation inputs

If you use the supplied `mesh_complete.ttl.gz`, use it directly as `--mesh`.
It already combines official MeSH with the supplied inactive dataset.
Skip source download supplements and the merge steps below.
For an existing installation, use `rdf update --backup` as described in
[Annual update](#annual-update). Add `--deleted` only when a deletion report
is available. A separate `extract-deleted` run is not required for this update.

Use this sequence when the selected English input needs namespace conversion or
inactive records, or when a supplied UMLS translation needs conversion.
Skip optional steps that do not apply. For dataset choices, use the
[wiki dataset guide](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
Use [the standalone tools reference](../src/tools/README.md) for arguments, input
formats, output naming, and limitations.

### 1. Stage the inputs

Create an unused staging directory, such as `MTW_DATA_DIR/imports/rdf/source-2026`.
Retain the downloaded originals and the matching old backup and change reports.
Use a different directory for each preparation attempt. The tools can overwrite
existing outputs.

The examples use the English file `MTW_DATA_DIR/downloads/mesh.nt.gz`.
Replace its year and paths for your selected data. Use the installed `mtw` command or the Windows `mtw.exe`.

For standalone Jena commands, make Java and `riot` available on `PATH`.
When redirecting RDF output to a file, preserve UTF-8 encoding.
Use your deployment guide for shell setup.

### 2. Prepare the English source

Select exactly one of these branches for the working English file.

If the downloaded namespace is the intended namespace, copy the file unchanged
to `MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz`.

If a reviewed mapping requires changing the versioned source namespace to the
unversioned namespace, create the working file with that mapping instead:

```text
mtw tools update-ns MTW_DATA_DIR/downloads/mesh.nt.gz http://id.nlm.nih.gov/mesh/2026/ http://id.nlm.nih.gov/mesh/ MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz
```

Use the actual old and new namespaces. Set `[sparqlconf] SOURCE_NS` to match the
result. For a retained versioned source, select the matching `SOURCE_NS` or use
`--source-ns` during preparation. Validate the working file:

```text
riot --validate MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz
```

### 3. Prepare optional inactive records

First check whether the selected English source already contains the required
inactive records. Generate only the supplements needed for that source.

For inactive records from the NLM endpoint, preserve any earlier
`mesh_inactive.ttl` output before running:

```text
mtw tools get-inactive
```

Confirm the prompt. The download is saved as
`MTW_DATA_DIR/imports/rdf/mesh_inactive.ttl`. After it completes, copy this file
to `MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive.ttl`.

The downloader queries the live endpoint without selecting the staged data year.
Check record coverage and namespace compatibility with the chosen source.
Review download errors and partial output before accepting the result.

For inactive records from an existing installation, supply its matching full RDF
backup. If a `deleted_mh.txt` report is available, add it as the second input:

```text
mtw tools extract-deleted MTW_DATA_DIR/backups/2026/old-mesh.nt.gz MTW_DATA_DIR/downloads/deleted_mh.txt --out MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive_backup.nt
```

This extractor requires the unversioned NLM source namespace. For other source
namespaces, obtain a reviewed compatible export or mapping before using it.
The extractor accepts N-Triples, Turtle, and N-Quads, plain or gzip-compressed.
Use the correct extension. Graph names are discarded.
Keep the complete original backup for recovery.
If no report is available, omit the second input. Retain the output from that run.
If `rdf update --backup` will load this backup, skip this separate extraction and
omit `mesh_inactive_backup.nt` from the source merge. The managed update accepts
the optional report through `--deleted`.

Validate each generated supplement and review representative deleted records:

```text
riot --validate MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive.ttl
riot --validate MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive_backup.nt
```

Run only the validation commands for files you generated. Confirm that supplement
IRIs use the same source namespace as `mesh-english.nt.gz` before merging.

### 4. Merge and validate the source

If no supplements are needed, use `mesh-english.nt.gz` directly and skip this step.
Otherwise combine the reviewed English source and supplements. This example
includes both optional files; remove any skipped file from both input lists:

```text
riot --validate MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive.ttl MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive_backup.nt
riot --output=NT MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive.ttl MTW_DATA_DIR/imports/rdf/source-2026/mesh_inactive_backup.nt > MTW_DATA_DIR/imports/rdf/source-2026/mesh-complete.nt
riot --validate MTW_DATA_DIR/imports/rdf/source-2026/mesh-complete.nt
```

Stop if any command fails. Retain the input files. Check the combined source's
year, namespaces, active and inactive record coverage, and representative records.
The plain N-Triples output is accepted as an RDF preparation input; compression
is optional. Keep translation RDF separate from this English source file.

### 5. Prepare optional translation input

For a supplied extended UMLS TSV translation, check its
[required column layout](../src/tools/README.md#extended-umls-tsv-input).
Use a `.txt` or `.txt.gz` input filename for the converter.
Convert it with the intended target language and namespace. This example uses
French; replace both values with those selected in the main INI:

```text
mtw tools trx2nt MTW_DATA_DIR/downloads/trans_only_2026_extended.txt fr http://id.mesh.fr/ --out MTW_DATA_DIR/imports/rdf/source-2026/translation
```

Validate the exact output filename reported by the tool. Its date suffix is the
run date. Check target language tags, preferred terms, custom concepts, and notes.
The converter emits unversioned MeSH source IRIs. Resolve any mismatch with a
versioned English source before loading.

For an existing MTW installation, use its matching backup for an annual update
through `rdf update --backup`. The TSV converter creates new resource identifiers.
Use a full dataset restore when recovering an installation.

### 6. Hand off the prepared inputs

Keep a record of the source year, namespaces, original inputs, and accepted output
paths. Use the actual prepared English file as `--mesh`:

- Without supplements: `MTW_DATA_DIR/imports/rdf/source-2026/mesh-english.nt.gz`.
- With supplements: `MTW_DATA_DIR/imports/rdf/source-2026/mesh-complete.nt`.

For a new English-only dataset, continue with [Initial load](#initial-load).
For reviewed translation input, continue with
[Load English and translation data](#load-english-and-translation-data), using the
accepted translation file as `--translations`. The CLI accepts `.nt`, `.nt.gz`,
`.ttl`, and `.ttl.gz` for English MeSH and translation inputs.
For an existing installation,
follow [Annual update](#annual-update), including its backup and year-change steps.
In Docker, use the matching deployment guide and container-visible input paths.

## Load English and translation data

Use `update` with reviewed translation RDF for a new translated installation or
an annual replacement. Use an unused RDF directory:

```text
mtw rdf update --instance-dir MTW_INSTANCE_DIR --fuseki-base MTW_DATA_DIR/rdf-2026 --target-year 2026 --mesh MTW_DATA_DIR/imports/rdf/mesh.nt.gz --translations MTW_DATA_DIR/imports/rdf/translation.nt.gz
```

Use the actual input filenames. Review
`MTW_DATA_DIR/rdf-2026/databases/mesh/missing-source.tsv` before
enabling writes. For an existing installation, first follow the backup and year
change steps in [Annual update](#annual-update).

## Serve and check

Start the prepared dataset in its own terminal or service:

```text
mtw rdf serve --instance-dir MTW_INSTANCE_DIR --fuseki-base MTW_DATA_DIR/rdf-2026 --port 3030
```

Check readiness from another terminal:

```text
mtw fuseki-health --host 127.0.0.1 --port 3030
```

Set the app and worker INI values:

```ini
[sparqlconf]
SPARQL_HOST = http://127.0.0.1:3030/
SPARQL_DATASET = mesh
```

Run a small `ASK { ?s ?p ?o }` query against
`http://127.0.0.1:3030/mesh/query`. Expect `true` for a populated dataset.
If initial data queries are slow, inspect the Fuseki logs and complete the data
checks before enabling writes. A successful health check alone does not validate
the dataset or its search index.
Then check the [post-operation checklist](operations.md#validate-before-enabling-writes).
For a new Python SQLite installation, run
`mtw instance init --instance-dir MTW_INSTANCE_DIR` before starting the worker and
app. Read the initial password from the private file reported by initialization.
For other installation types, follow your deployment guide for database initialization.
For development only, `mtw rdf serve --ui` enables an anonymous administration UI.
Follow the [serve command restrictions](cli.md#commands).
Do not use the UI to delete prepared storage.

## Restore RDF

Stop all writers and Fuseki. Keep the failed or previous storage unchanged.
Use an unused RDF directory and the complete backup:

```text
mtw rdf restore --instance-dir MTW_INSTANCE_DIR --fuseki-base MTW_DATA_DIR/rdf-restored --backup MTW_DATA_DIR/backups/rdf/before-update.nq.gz
```

Select a complete backup with the required graph coverage; see
[RDF backup and restore input limits](cli.md#rdf-input-formats).
Restore management data and instance files from the matching snapshot when
recovering a complete installation.
See [Restore a native installation](operations.md#restore-a-native-installation).
Serve the new directory only after restore succeeds.

## Annual update

Complete any required [application upgrade](operations.md#upgrade-an-installation)
before updating the MeSH year.

Complete the [annual editorial preparation](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates#umls-data-exports)
before the maintenance window.

1. Stop writers and Fuseki. Take a matching [backup](operations.md#back-up-a-native-installation).
   Keep services stopped.
2. With all services stopped, retain the full backup. Move the contents of the
   configured triplestore and text index directories to separate rollback
   directories, or clear both directories after verifying the backup.
   Keep `SPARQL_DATASET`, `FUSEKI_BASE`, and `instance/conf/mesh.ttl` unchanged.
   Both storage directories must be empty or absent.
   Keep the current instance and management database.
3. Use the full RDF dump from the matching backup.
   Do not run the legacy `mtw tools nt2trx` tool for MTW 1.8.0 annual updates.
   Use the supplied `mesh_complete.ttl.gz` or prepare an equivalent English
   source with the required inactive dataset. Load it with the full backup:

   ```text
   mtw rdf update --instance-dir MTW_INSTANCE_DIR --target-year 2027 --mesh mesh_complete.ttl.gz --backup MTW_DATA_DIR/backups/sets/before-update/fuseki.nq.gz
   ```

   Put `mesh_complete.ttl.gz` in `MTW_DATA_DIR/imports/rdf`.
   Use the actual path to `fuseki.nq.gz` in your matching backup set.
   If a deletion report is available, add `--deleted deleted_mh.txt` and put it
   in the same import directory. Otherwise omit `--deleted`.

4. Review `missing-source.tsv` in the configured triplestore directory. Resolve unexpected
   references with the editorial team. Check custom concepts and inactive records.
5. Apply the year change:

   ```text
   mtw instance update-year --instance-dir MTW_INSTANCE_DIR --target-year 2027
   ```

6. Keep the service's dataset name, storage paths, and `FUSEKI_BASE` unchanged.
   Review source namespace changes separately. Keep the target namespace and
   language unchanged unless a separate migration was approved.
7. Start Fuseki, the worker, and the app. Complete
   [validation](operations.md#validate-before-enabling-writes) and the wiki's
   editorial review before enabling writes.
   After confirming the new dataset and year, have a manager or administrator
   reset the initial statistics in the Manage dashboard.

For a standalone full Fuseki backup, use
[Standalone Fuseki update from a full backup](#standalone-fuseki-update-from-a-full-backup).
For accepted formats, see [CLI input limits](cli.md#rdf-input-formats).
On failure, retain the previous storage. Follow [rollback](operations.md#rollback).

## Standalone Fuseki update from a full backup

Follow [Annual update](#annual-update). In step 3, use your standalone full backup:

1. Put both input files in `MTW_DATA_DIR/imports/rdf`.
2. Run the update:

   ```text
   mtw rdf update --instance-dir MTW_INSTANCE_DIR --target-year 2027 --mesh mesh_complete.ttl.gz --backup mesh-full.nq.gz
   ```

3. Continue with step 4 of [Annual update](#annual-update).

For accepted inputs and path selection, see [CLI input limits](cli.md#rdf-input-formats)
and [RDF input filenames](cli.md#rdf-input-filenames).
