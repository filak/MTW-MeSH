# Native RDF tasks

Replace `<YEAR>` with the selected MeSH year before running commands.

These procedures use the management CLI. For containers, follow
[complete Docker operations](docker.md) or
[Fuseki for host development](docker-development.md).
For dataset choices, see [Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).

## Prerequisites

Complete [CLI installation and runtime prerequisites](cli.md) for your environment.
Get Jena and Fuseki distributions from [Apache Jena](https://jena.apache.org/download/).
Keep the Jena command distribution and the Fuseki server distribution separate.
Keep the full Jena distribution, including its `lib/` directory.

Replace `MTW_ROOT` in the examples with the absolute path to your installation's
working directory. Replace input, backup, and storage paths as needed.
Run native commands with the same configuration and storage settings.
Use [CLI configuration](cli.md#select-configuration) to select the main INI,
Java runtime, Jena and Fuseki distributions, runtime base, and assembler.
Keep RDF storage on a local disk. Prevent external access to the Fuseki port
with host firewall rules.
Restrict SPARQL update access to authenticated, trusted clients.

For a new Python installation, prepare the instance:

```text
mtw instance prepare --instance-dir MTW_ROOT/instance
```

Review `MTW_ROOT/instance/conf/mtw.ini`. Keep `[appconf] TARGET_YEAR`, its year
history, and `[sparqlconf] TARGET_LANG`, `SOURCE_NS`, and `TARGET_NS` consistent
with the selected data. Set `[worker] API_STATUS = private` explicitly.
For full-backup recovery, restore into an unused instance first, then prepare its resources.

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
N-Triples or Turtle file into your input directory. Plain and gzip-compressed
files are supported. See [RDF input formats](cli.md#rdf-input-formats).
Check its year and source namespace.
For translated input, use [Load English and translation data](#load-english-and-translation-data).

1. Stop the app, worker, and any Fuseki process using the selected storage.
2. Select an unused RDF directory. Keep previous storage for rollback.
3. Validate the selected instance configuration:

   ```text
   mtw instance validate --instance-dir MTW_ROOT/instance
   ```

4. Load the input:

   ```text
   mtw rdf clean --instance-dir MTW_ROOT/instance --fuseki-base MTW_ROOT/rdf --year "<YEAR>" --mesh MTW_ROOT/imports/mesh.nt.gz
   ```

5. Continue with [Serve and check](#serve-and-check).

## Prepare optional source and translation inputs

Use this sequence when the selected English input needs namespace conversion or
inactive records, or when a supplied UMLS translation needs conversion.
Select the steps required for your inputs. For dataset choices, use the
[wiki dataset guide](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
Use [the standalone tools reference](../src/tools/README.md) for arguments, input
formats, output naming, and limitations.

### 1. Stage the inputs

Create an unused staging directory, such as `MTW_ROOT/imports/source`.
Retain the downloaded originals and the matching old backup and change reports.
Use a different directory for each preparation attempt. The tools can overwrite
existing outputs.

The examples use the English file `MTW_ROOT/downloads/mesh.nt.gz`.
Replace its year and paths for your selected data. Run source tools from the
matching repository root with its Python environment active.

For standalone Jena commands, make Java and `riot` available on `PATH`.
When redirecting RDF output to a file, preserve UTF-8 encoding.
Use your deployment guide for shell setup.

### 2. Prepare the English source

Select exactly one of these branches for the working English file.

If the downloaded namespace is the intended namespace, copy the file unchanged
to `MTW_ROOT/imports/source/mesh-english.nt.gz`.

If a reviewed mapping requires changing the versioned source namespace to the
unversioned namespace, create the working file with that mapping instead:

```text
python src/tools/update-ns.py MTW_ROOT/downloads/mesh.nt.gz "http://id.nlm.nih.gov/mesh/<YEAR>/" http://id.nlm.nih.gov/mesh/ MTW_ROOT/imports/source/mesh-english.nt.gz
```

Use the actual old and new namespaces. Set `[sparqlconf] SOURCE_NS` to match the
result. For a retained versioned source, select the matching `SOURCE_NS` or use
`--source-ns` during preparation. Validate the working file:

```text
riot --validate MTW_ROOT/imports/source/mesh-english.nt.gz
```

### 3. Prepare optional inactive records

Select one path according to the availability of the matching NLM RDF release.
Path A needs only the previous full backup and the deletion report.
Both paths produce `MTW_ROOT/imports/source/mesh_inactive.nt`.
Use the reviewed output from one preparation attempt.

These examples require the unversioned NLM source namespace. For other source
namespaces, obtain a reviewed compatible export or mapping before proceeding.
Use the [tool reference](../src/tools/README.md) for supported formats and
current-source conflict checks. Keep the complete original backup for recovery.

#### Path A: Before NLM publishes the new RDF release

Use the previous full RDF backup and the new year's `deleted_mh.txt` to identify
obsolete records while the live RDF endpoint still serves an earlier release.

1. Retain the MTW full RDF backup and the new year's `deleted_mh.txt`.
2. Recover the obsolete records without `--current-source`:

   ```text
   mtw tools extract-deleted MTW_ROOT/backups/old-mesh.nt.gz MTW_ROOT/downloads/deleted_mh.txt --out MTW_ROOT/imports/source/mesh_inactive.nt
   ```

3. Validate the supplement and review representative deleted records:

   ```text
   riot --validate MTW_ROOT/imports/source/mesh_inactive.nt
   ```

Keep `deleted_mh.txt` in this path. Newly deleted records can still be active in
the backup. The output retains historical linked concepts and terms.
It is a recovered obsolete-record supplement, not the complete new-year source.

Keep the supplement for review until the matching new-year English source is available.
Use that new-year source for `--current-source`: reported deletions can still be
active in the previous-year backup. Before combining historical data with
that source, follow Path B or regenerate the backup supplement using the
`--current-source` rules in the [tool reference](../src/tools/README.md#current-source).
Review conflicts against the matching release before merging the supplement.

#### Path B: After NLM publishes the matching RDF release

Use the official RDF release and the inactive data from the matching live
endpoint. Check the release year and representative records before downloading.
Confirm that the endpoint year matches the local file before using the download.

1. Use the matching official RDF release as `mesh-english.nt.gz` in step 2 above.
2. Move any existing `mesh_inactive.ttl` out of the selected instance's
   `MTW_DATA_DIR/imports/rdf` directory. Preserve it for comparison. An existing
   file causes the downloader to skip the download.
3. Download the inactive data and confirm the prompt:

   ```text
   mtw tools get-inactive
   ```

4. Copy the completed `MTW_DATA_DIR/imports/rdf/mesh_inactive.ttl` to
   `MTW_ROOT/imports/source/mesh_inactive_nlm.ttl`. Filter it against the
   official source with `--current-source`:

   ```text
   mtw tools extract-deleted MTW_ROOT/imports/source/mesh_inactive_nlm.ttl --current-source MTW_ROOT/imports/source/mesh-english.nt.gz --out MTW_ROOT/imports/source/mesh_inactive.nt
   riot --validate MTW_ROOT/imports/source/mesh_inactive.nt
   ```

5. Review obsolete-record coverage in the filtered Path B supplement.
   If required records are missing, investigate them before accepting the source.
   Preserve records from the matching official release and the fresh NLM supplement
   when reviewing historical data.

### 4. Merge and validate the source

Run this step only when the matching new-year English source is available.
For Path A, regenerate the supplement against the matching release with
`--current-source` before importing it.
For `rdf update --translations`, use `--inactive` to import the reviewed
supplement separately:

```text
mtw rdf update --instance-dir MTW_ROOT/instance --year "<YEAR>" --mesh MTW_ROOT/imports/source/mesh-english.nt.gz --inactive MTW_ROOT/imports/source/mesh_inactive.nt --translations MTW_ROOT/imports/translation.nt.gz
```

Run the import during the [annual update](#annual-update), after its backup and
service-stop steps. Use `--inactive` with `--translations`.
Resolve conflicting historical labels and links during supplement review.
See the [CLI reference](cli.md#rdf-input-formats) for accepted inputs and limits.

For a complete English file needed by another workflow, use the manual merge
below instead. Pass the merged file as `--mesh` by itself, together with the
translation input required by your workflow.
If no supplement is needed, use `mesh-english.nt.gz` directly and skip this step.
If the selected path produced a nonempty supplement, confirm that its IRIs use
the same source namespace as `mesh-english.nt.gz`. Merge only that supplement:

```text
riot --validate MTW_ROOT/imports/source/mesh-english.nt.gz MTW_ROOT/imports/source/mesh_inactive.nt
riot --output=NT MTW_ROOT/imports/source/mesh-english.nt.gz MTW_ROOT/imports/source/mesh_inactive.nt > MTW_ROOT/imports/source/mesh-complete.nt
riot --validate MTW_ROOT/imports/source/mesh-complete.nt
```

Stop if any command fails. Retain the input files. Check the combined source's
year, namespaces, active and inactive record coverage, and representative records.
Check shared concepts for conflicting labels and preferred-term links.
The plain N-Triples output is accepted as an RDF preparation input; compression
is optional. Keep translation RDF separate from this English source file.

### 5. Prepare optional translation input

For a supplied extended UMLS TSV translation, check its
[required column layout](../src/tools/README.md#extended-umls-tsv-input).
Use a `.txt` or `.txt.gz` input filename for the converter.
Convert it with the intended target language and namespace. This example uses
French; replace both values with those selected in the main INI:

```text
python src/tools/mesh-trx2nt.py MTW_ROOT/downloads/trans_only_extended.txt fr http://id.mesh.fr/ --out MTW_ROOT/imports/source/translation
```

Validate the exact output filename reported by the tool. Its date suffix is the
run date. Check target language tags, preferred terms, custom concepts, and notes.
The converter emits unversioned MeSH source IRIs. Resolve any mismatch with a
versioned English source before loading.

For an existing MTW installation, use translations from its matching backup for
an annual update. The TSV converter creates new resource identifiers. Use a full
dataset restore when recovering an installation.

### 6. Hand off the prepared inputs

Keep a record of the source year, namespaces, original inputs, and accepted output
paths. Use the actual prepared English file as `--mesh`:

- Without supplements: `MTW_ROOT/imports/source/mesh-english.nt.gz`.
- With supplements: `MTW_ROOT/imports/source/mesh-complete.nt`.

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
mtw rdf update --instance-dir MTW_ROOT/instance --fuseki-base MTW_ROOT/rdf --year "<YEAR>" --mesh MTW_ROOT/imports/mesh.nt.gz --translations MTW_ROOT/imports/translation.nt.gz
```

Use the actual input filenames. Review
`MTW_ROOT/rdf/databases/mesh/missing-source.tsv` before
enabling writes. For an existing installation, first follow the backup and year
change steps in [Annual update](#annual-update).

## Serve and check

Start the prepared dataset in its own terminal or service:

```text
mtw rdf serve --instance-dir MTW_ROOT/instance --fuseki-base MTW_ROOT/rdf --port 3030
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
checks before enabling writes. Validate the dataset and its search index after
the health check succeeds.
Then check the [post-operation checklist](operations.md#validate-before-enabling-writes).
For a new Python SQLite installation, run
`mtw instance init --instance-dir MTW_ROOT/instance` before starting the worker and
app. Read the initial password from the private file reported by initialization.
For other installation types, follow your deployment guide for database initialization.
For development only, `mtw rdf serve --ui` enables an anonymous administration UI.
Follow the [serve command restrictions](cli.md#commands).
Manage prepared storage with the CLI procedures in this guide.

## Restore RDF

Stop all writers and Fuseki. Keep the failed or previous storage unchanged.
Use an unused RDF directory and the complete backup:

```text
mtw rdf restore --instance-dir MTW_ROOT/instance --fuseki-base MTW_ROOT/rdf-restored --backup MTW_ROOT/backups/rdf/before-update.nq.gz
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
Prepare the full English source, including required obsolete records, with the
appropriate [inactive-record preparation path](#3-prepare-optional-inactive-records).
Select the path according to the availability of the matching NLM RDF release.

1. Stop writers and Fuseki. Take a matching [backup](operations.md#back-up-a-native-installation).
   Keep services stopped.
2. With all services stopped, retain the full backup. Move the contents of the
   configured triplestore and text index directories to separate rollback
   directories, or clear both directories after verifying the backup.
   Keep `SPARQL_DATASET`, `FUSEKI_BASE`, and `instance/conf/mesh.ttl` unchanged.
   Both storage directories must be empty or absent.
   Keep the current instance and management database.
3. Use reviewed `translation.nt.gz` from the `mtw backup` set.
   Load the new English RDF with this translation file:

   ```text
   mtw rdf update --instance-dir MTW_ROOT/instance --year "<YEAR>" --mesh mesh.nt.gz --translations MTW_ROOT/backups/sets/before-update/translation.nt.gz
   ```

   Put `mesh.nt.gz` in the selected instance's `_data/imports/rdf` directory.

4. Review `missing-source.tsv` in the configured triplestore directory. Resolve unexpected
   references with the editorial team. Check custom concepts and inactive records.
5. Apply the year change:

   ```text
   mtw instance update-year --instance-dir MTW_ROOT/instance --year "<YEAR>"
   ```

6. Keep the service's dataset name, storage paths, and `FUSEKI_BASE` unchanged.
   Review source namespace changes separately. Keep the target namespace and
   language unchanged unless a separate migration was approved.
7. Start Fuseki, the worker, and the app. Complete
   [validation](operations.md#validate-before-enabling-writes) and the wiki's
   editorial review before enabling writes.
   After confirming the new dataset and year, have a manager or administrator
   reset the initial statistics in the Manage dashboard.

If you have a full Fuseki backup instead of a translation file, use
[Standalone Fuseki update from a full backup](#standalone-fuseki-update-from-a-full-backup).
For accepted formats, see [CLI input limits](cli.md#rdf-input-formats).
On failure, retain the previous storage. Follow [rollback](operations.md#rollback).

## Standalone Fuseki update from a full backup

Follow [Annual update](#annual-update). In step 3, use the full backup instead
of the translation file:

1. Put both input files in the selected instance's `_data/imports/rdf` directory.
2. Run the update:

   ```text
   mtw rdf update --instance-dir MTW_ROOT/instance --year "<YEAR>" --mesh mesh.nt.gz --backup mesh-full.nq.gz
   ```

3. Continue with step 4 of [Annual update](#annual-update).

For accepted inputs and path selection, see [CLI input limits](cli.md#rdf-input-formats)
and [RDF input filenames](cli.md#rdf-input-filenames).
