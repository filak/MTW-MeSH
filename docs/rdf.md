# Native RDF tasks

These procedures use the management CLI on Windows
or Linux. For containers, follow [complete Docker operations](docker.md) or
[Fuseki for host development](docker-development.md).
For dataset choices, see [Loading MeSH datasets](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).

## Prerequisites

Use the [Windows executable](cli.md#use-the-windows-executable), or install
the CLI with [pip](cli.md#install-with-pip). Install Java 21 and matching Apache Jena and
Fuseki 5.6.0. Get distributions from [Apache Jena](https://jena.apache.org/download/).
Keep the Jena command distribution and the Fuseki server distribution separate.
Keep the full Jena distribution, including its `lib/` directory.

The examples use absolute paths. Replace them for your installation.
Run native commands with the same configuration and storage settings.
Add this section to the selected main INI file. Paths are relative to that INI
unless absolute:

```ini
[management]
JENA_HOME = C:/Programs/apache-jena-5.6.0
FUSEKI_HOME = C:/Programs/apache-jena-fuseki-5.6.0
FUSEKI_BASE = D:/MTW/fuseki-runtime
JAVA = C:/Programs/Java/jdk-21/bin/java.exe
DATA_DIR = D:/MTW/rdf-2026
BACKUP_DIR = D:/MTW/backups
```

On Linux, use the corresponding absolute paths and Java executable.
Keep RDF storage on a local disk. Prevent external access to the Fuseki port
with host firewall rules. `mtw rdf serve` does not provide a bind-address option.
Do not expose an unauthenticated SPARQL update endpoint publicly.

For a new Python installation, prepare the instance:

```text
mtw instance prepare --instance-dir C:/MTW/instance
```

Review `C:/MTW/instance/conf/mtw.ini`. Keep `[appconf] TARGET_YEAR`, its year
history, and `[sparqlconf] TARGET_LANG`, `SOURCE_NS`, and `TARGET_NS` consistent
with the selected data. Set `[worker] API_STATUS = private` explicitly.
Do not run preparation before restoring a full backup into an unused instance.

The default assembler is the packaged Jena 5 MTW assembler. For a reviewed custom
assembler, use `--assembler FILE`. It must define one `tdb2:location` and one
`text:directory`. Preserve the MTW search fields and analyzers.
See [CLI configuration](cli.md#select-configuration) for all overrides.

### Native Java memory

Select a heap limit for the dataset and available host memory. Leave memory for
the MTW app, worker, operating system, and other processes. For example, an
8 GiB maximum heap can be selected in the current PowerShell session:

```powershell
$env:JDK_JAVA_OPTIONS = '-Xmx8g'
```

Set this before starting native RDF preparation or serving. Retain any other
required Java options when setting the value. The setting applies to Java
processes launched from that session; restart an existing process to apply a change.
See the Java reference for [JDK_JAVA_OPTIONS and heap options](https://docs.oracle.com/en/java/javase/21/docs/specs/man/java.html).

For a Windows service, set the value in its service environment as described in
[Windows service setup](windows.md#install-windows-services). The 8 GiB value is
an example, not a required allocation. For Docker, use the memory settings in the
matching deployment guide.

## Initial load

Use this procedure for a new English-only dataset. Download the selected official
N-Triples file into your input directory. Check its year and source namespace.
For translated input, use [Load English and translation data](#load-english-and-translation-data).

1. Stop the app, worker, and any Fuseki process using the selected storage.
2. Select an unused RDF directory. Keep previous storage for rollback.
3. Validate the selected instance configuration:

   ```text
   mtw instance validate --instance-dir C:/MTW/instance
   ```

4. Load the input:

   ```text
   mtw rdf clean --instance-dir C:/MTW/instance --data-dir D:/MTW/rdf-2026 --year 2026 --mesh D:/MTW/imports/mesh2026.nt.gz
   ```

5. Continue with [Serve and check](#serve-and-check).

For packaged Windows installations, add the absolute `--config` path to every
`mtw` command, such as `C:/Programs/MTW/instance/conf/mtw.ini`, and select the
package's instance directory. See [Windows installation](windows.md).

## Prepare optional source and translation inputs

Use this sequence when the selected English input needs namespace conversion or
inactive records, or when a supplied UMLS translation needs conversion.
Skip optional steps that do not apply. For dataset choices, use the
[wiki dataset guide](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).
Use [the standalone tools reference](../src/tools/README.md) for arguments, input
formats, output naming, and limitations.

### 1. Stage the inputs

Create an unused staging directory, such as `D:/MTW/imports/source-2026`.
Retain the downloaded originals and the matching old backup and change reports.
Use a different directory for each preparation attempt. The tools can overwrite
existing outputs.

The examples use the English file `D:/MTW/downloads/mesh2026.nt.gz`.
Replace its year and paths for your selected data. Run source tools from the
matching repository root with its Python environment active.

For standalone Jena commands on Windows, select Java and Jena in the current
PowerShell session. Use your actual installation paths:

```powershell
$env:JAVA_HOME = 'C:\Programs\Java\jdk-21'
$env:Path = "$env:JAVA_HOME\bin;C:\Programs\apache-jena-5.6.0\bat;$env:Path"
```

Use PowerShell 7 for the redirection examples below. On Linux, use Bash and
replace the Windows paths and file-copy command with their local equivalents.
The `riot` command must be on `PATH`. Do not use Windows PowerShell 5.1's default
file redirection for RDF text.

### 2. Prepare the English source

Select exactly one of these branches for the working English file.

If the downloaded namespace is the intended namespace, copy the file unchanged:

```powershell
Copy-Item -LiteralPath 'D:\MTW\downloads\mesh2026.nt.gz' -Destination 'D:\MTW\imports\source-2026\mesh-english.nt.gz'
```

If a reviewed mapping requires changing the versioned source namespace to the
unversioned namespace, create the working file with that mapping instead:

```text
python src/tools/update-ns.py D:/MTW/downloads/mesh2026.nt.gz http://id.nlm.nih.gov/mesh/2026/ http://id.nlm.nih.gov/mesh/ D:/MTW/imports/source-2026/mesh-english.nt.gz
```

Use the actual old and new namespaces. Set `[sparqlconf] SOURCE_NS` to match the
result. For a retained versioned source, select the matching `SOURCE_NS` or use
`--source-ns` during preparation. Validate the working file:

```text
riot --validate D:/MTW/imports/source-2026/mesh-english.nt.gz
```

### 3. Prepare optional inactive records

First check whether the selected English source already contains the required
inactive records. Generate only the supplements needed for that source.

For inactive records from the NLM endpoint, preserve any earlier
`src/tools/mesh_inactive.ttl` output before running:

```text
python src/tools/mesh-get-inactive.py
```

Confirm the prompt. After the download completes, copy the output to staging:

```powershell
Copy-Item -LiteralPath 'src\tools\mesh_inactive.ttl' -Destination 'D:\MTW\imports\source-2026\mesh_inactive.ttl'
```

The downloader queries the live endpoint without selecting the staged data year.
Check record coverage and namespace compatibility with the chosen source.
Review download errors and partial output before accepting the result.

For newly deleted records, supply a matching gzip-compressed N-Triples backup
and the annual `deleted_mh.txt` report:

```text
python src/tools/mesh-extract-deleted.py D:/MTW/backups/old-mesh.nt.gz D:/MTW/downloads/deleted_mh.txt --out D:/MTW/imports/source-2026/mesh_inactive_new.nt
```

This extractor requires the unversioned NLM source namespace. For other source
namespaces, obtain a reviewed compatible export or mapping before using it.
If only an N-Quads backup is available, obtain a compatible N-Triples export
first. Do not rename `.nq.gz` to `.nt.gz` or pass N-Quads to this extractor.
Keep the complete original backup for recovery.

Validate each generated supplement and review representative deleted records:

```text
riot --validate D:/MTW/imports/source-2026/mesh_inactive.ttl
riot --validate D:/MTW/imports/source-2026/mesh_inactive_new.nt
```

Run only the validation commands for files you generated. Confirm that supplement
IRIs use the same source namespace as `mesh-english.nt.gz` before merging.

### 4. Merge and validate the source

If no supplements are needed, use `mesh-english.nt.gz` directly and skip this step.
Otherwise combine the reviewed English source and supplements. This example
includes both optional files; remove any skipped file from both input lists:

```text
riot --validate D:/MTW/imports/source-2026/mesh-english.nt.gz D:/MTW/imports/source-2026/mesh_inactive.ttl D:/MTW/imports/source-2026/mesh_inactive_new.nt
riot --output=NT D:/MTW/imports/source-2026/mesh-english.nt.gz D:/MTW/imports/source-2026/mesh_inactive.ttl D:/MTW/imports/source-2026/mesh_inactive_new.nt > D:/MTW/imports/source-2026/mesh-complete.nt
riot --validate D:/MTW/imports/source-2026/mesh-complete.nt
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
python src/tools/mesh-trx2nt.py D:/MTW/downloads/trans_only_2026_extended.txt fr http://id.mesh.fr/ --out D:/MTW/imports/source-2026/translation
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

- Without supplements: `D:/MTW/imports/source-2026/mesh-english.nt.gz`.
- With supplements: `D:/MTW/imports/source-2026/mesh-complete.nt`.

For a new English-only dataset, continue with [Initial load](#initial-load).
For reviewed translation input, continue with
[Load English and translation data](#load-english-and-translation-data), using the
accepted translation file as `--translations`. For an existing installation,
follow [Annual update](#annual-update), including its backup and year-change steps.
In Docker, use the matching deployment guide and container-visible input paths.

## Load English and translation data

Use `update` with reviewed translation RDF for a new translated installation or
an annual replacement. Use an unused RDF directory:

```text
mtw rdf update --instance-dir C:/MTW/instance --data-dir D:/MTW/rdf-2026 --year 2026 --mesh D:/MTW/imports/mesh2026.nt.gz --translations D:/MTW/imports/translation.nt.gz
```

Use the actual input filenames. Review `D:/MTW/rdf-2026/missing-source.tsv` before
enabling writes. For an existing installation, first follow the backup and year
change steps in [Annual update](#annual-update).

## Serve and check

Start the prepared dataset in its own terminal or service:

```text
mtw rdf serve --instance-dir C:/MTW/instance --data-dir D:/MTW/rdf-2026 --port 3030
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
`mtw instance init --instance-dir C:/MTW/instance` before starting the worker and
app. Read the initial password from the private file reported by initialization.
For packaged Windows or server database initialization, follow
[Windows installation](windows.md#prepare-a-new-installation).
For development only, `mtw rdf serve --ui` enables an anonymous administration UI.
Restrict it to local access. Do not use the UI to delete prepared storage.

## Restore RDF

Stop all writers and Fuseki. Keep the failed or previous storage unchanged.
Use an unused RDF directory and the complete backup:

```text
mtw rdf restore --instance-dir C:/MTW/instance --data-dir D:/MTW/rdf-restored --backup D:/MTW/backups/rdf/before-update.nq.gz
```

Use N-Quads to preserve named graphs. Restore management data and instance files
from the matching snapshot when recovering a complete installation.
See [Restore a native installation](operations.md#restore-a-native-installation).
Serve the new directory only after restore succeeds.

## Annual update

For a legacy Windows installation, complete [the application upgrade](windows-legacy-upgrade.md)
before updating the MeSH year.

Complete the [annual editorial preparation](https://github.com/filak/MTW-MeSH/wiki/MeSH-Annual-Updates#umls-data-exports)
before the maintenance window.

1. Stop writers and Fuseki. Take a matching [backup](operations.md#back-up-a-native-installation).
   Keep services stopped.
2. Select a fresh RDF directory. Keep the current instance and management database.
3. Use reviewed `translation.nt.gz` from the `mtw backup` set.
   Do not run the legacy `mesh-nt2trx.py` tool for MTW 1.8.0 annual updates.
   Load the new English RDF with this translation file:

   ```text
   mtw rdf update --instance-dir C:/MTW/instance --data-dir D:/MTW/rdf-2027 --year 2027 --mesh D:/MTW/imports/mesh2027.nt.gz --translations D:/MTW/backups/sets/before-update/translation.nt.gz
   ```

4. Review the missing-source report in the new RDF directory. Resolve unexpected
   references with the editorial team. Check custom concepts and inactive records.
5. Apply the year change:

   ```text
   mtw instance update-year --instance-dir C:/MTW/instance --year 2027
   ```

6. Update the service's `DATA_DIR` or `--data-dir` to the new directory.
   Review source namespace changes separately. Keep the target namespace and
   language unchanged unless a separate migration was approved.
7. Start Fuseki, the worker, and the app. Complete
   [validation](operations.md#validate-before-enabling-writes) and the wiki's
   editorial review before enabling writes.
   After confirming the new dataset and year, have a manager or administrator
   reset the initial statistics in the Manage dashboard.

For legacy N-Triples inputs, see [CLI input limits](cli.md#commands).
A full Fuseki `.nq.gz` backup can supply translations with `--backup FILE` instead
of `--translations FILE`. See the standalone procedure below.
On failure, retain the previous storage. Follow [rollback](operations.md#rollback).

## Standalone Fuseki update from a full backup

1. Stop the MTW app, worker, and Fuseki. Keep the full Fuseki backup and the new
   English MeSH dataset available.
2. Copy the service's assembler to `mesh2027.ttl`. Set `tdb2:location` and
   `text:directory` to separate unused directories. Use absolute paths.
   Preserve the dataset name, MTW search fields, and analyzers.
3. Run the update with the full backup:

   ```text
   mtw rdf update --year 2027 --mesh D:/MTW/imports/mesh2027.nt.gz --backup D:/MTW/backups/mesh-full.nq.gz --assembler D:/MTW/conf/mesh2027.ttl --assembler-paths
   ```

4. Review `missing-source.tsv` in the selected database directory with the
   editorial team. Complete the year change and validation steps in the annual
   update procedure above.
5. Configure the standalone Fuseki service to use `mesh2027.ttl`. Start Fuseki,
   the worker, and the MTW app. Validate before enabling writes.

For accepted inputs and path selection, see [CLI input limits](cli.md#commands)
and [CLI configuration](cli.md#select-configuration).
