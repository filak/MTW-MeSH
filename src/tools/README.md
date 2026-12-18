# Standalone RDF tools

Replace `<YEAR>` with the selected MeSH year before running commands.

Use `mtw tools` from the installed Python package or `mtw.exe tools` on Windows.
Run `mtw tools --help` to list commands. No tool reads the MTW instance configuration
or requires the database, worker, or Fuseki. A new inactive download requires NLM access.
The RDF-input tools `update-ns`, `nt2trx`, and `extract-deleted` require Java and
the full Apache Jena distribution. Set `JENA_HOME`, or use `--jena-home PATH`.
Select Java with `--java`, `MTW_JAVA`, `JAVA_HOME`, or `java` on `PATH`, in that order.
Use `--java-options` for JVM options. These tools do not read Java settings from the INI.
Docker includes Java and Jena. `trx2nt` and `get-inactive` do not require them.
Use `MTW_INSTANCE_DIR` or `--instance-dir PATH` to select the instance directory.
The default is `./instance`. Use `MTW_DATA_DIR` to select a separate data directory.
If it is unset or empty, tools use `MTW_INSTANCE_DIR/_data`.
Bare input filenames and output prefixes select `MTW_DATA_DIR/imports/rdf/`.
Default outputs also use this directory. Relative paths with a directory start
in `MTW_DATA_DIR`. For example, `backups/previous/mesh_bkp.nt.gz` selects
`MTW_DATA_DIR/backups/previous/mesh_bkp.nt.gz`.
Absolute paths remain supported. To select a file in the
current directory, use its absolute path. Tools do not read `.env`.
Tools report progress to the console and `MTW_INSTANCE_DIR/logs/mtw_cli.log`.
They create the log directory when needed. Long phases report activity every
30 seconds. See [CLI progress and logs](../../docs/cli.md#progress-and-logs).
Interactive progress bars clear and redraw around console log messages.
Redirected output contains phase and activity logs without animated bars.

Use the management [CLI reference](../../docs/cli.md) for managed backup, restore,
and RDF preparation. Use [native RDF tasks](../../docs/rdf.md) for complete procedures.
For dataset selection and editorial decisions, use the
[wiki](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).

Work on copies in a staging directory. Retain the original inputs. Use new output
names or directories for each run. Some tools overwrite their output files.
Validate generated RDF with Jena `riot --validate` and check its contents before
loading it. Check data coverage after the tool completes successfully.

## Tool reference

RDF inputs accept `.nt`, `.ttl`, `.nq`, and their `.gz` variants.
Use the extension for the actual serialization. All graphs are merged into one
graph. Graph names are discarded. The original input files are retained.
Malformed RDF fails before a transformed output is published.

| Tool | Purpose and input | Arguments | Output and limits |
| --- | --- | --- | --- |
| `mtw tools update-ns` | Replace an IRI prefix in RDF. | `inputFile ns_old ns_new outputFile` | Writes gzip N-Triples to the explicit output path. Use `.nt.gz`. Changes resource and datatype IRIs. Preserves literal text. Review identifier changes separately. |
| `mtw tools get-inactive` | Fetch inactive records from the fixed NLM SPARQL endpoint. | No CLI arguments. Confirm the interactive prompt for a new download. | Writes `mesh_inactive.ttl` in `MTW_DATA_DIR/imports/rdf/`. An existing file is reused without validation. Delete it to download again. New downloads require resource and triple counts. Each resource must have 1 to 9,000 triples. The tool validates each resource's triple count and the initial and final totals. Unavailable counts, mismatches, or unsupported resource sizes return exit code 1. New downloads use a temporary file until validation succeeds. Failures and interruptions remove the temporary file. |
| `mtw tools extract-deleted` | Recover official inactive records from an RDF backup. An optional `deleted_mh.txt` adds newly deleted records. | `meshrdf [deleted] [--current-source FILE] [--out FILE]` | Writes plain N-Triples; default `mesh_inactive_backup.nt` in `MTW_DATA_DIR/imports/rdf/`. Always selects backup subjects with boolean `meshv:active false`. Follows descriptor-to-concept and concept-to-term links. Excludes MTW translation predicates. Uses unversioned NLM MeSH resource IRIs. Optional `--current-source FILE` accepts the supported RDF formats and excludes all backup triples for subjects present in that source. An explicitly active current subject that the backup or report identifies as inactive fails. The output must differ from the current source. Without this option, historical linked subjects can conflict with the current source when merged. An optional report requires tab-separated `Language`, `DescriptorUI`, `ConceptUI`, and `String` columns; selects `ENG` rows. Missing report identifiers or linked resources fail. Writes one false active marker per selected inactive or reported subject. Prefixes matching report labels with `[OBSOLETE] ` only once. Processes RDF without retaining the complete graph in memory. Replaces the destination only after success. Failures remove temporary files and return exit code 1. |
| `mtw tools trx2nt` | Convert extended UMLS translation TSV, plain or gzipped, into translation RDF. | `inputFile langCode meshxPrefix [--out PREFIX]` | Writes `PREFIX-LANGUAGE_YYYY-MM-DD.nt.gz`; default prefix `mesh-trx`. Requires the 11 columns below in order. Match `langCode` and `meshxPrefix` to `TARGET_LANG` and `TARGET_NS`. Generates new UUIDs for translated resources. Use a full RDF backup to preserve existing resource identifiers for recovery. |
| `mtw tools nt2trx` | Extract MTW translation predicates from RDF. | `inputFile [--out PREFIX]` | Writes `PREFIX_YYYY-MM-DD.nt.gz`; default prefix `mtw-trx`. Selects the fixed `http://www.medvik.cz/schema/mesh/vocab/#` predicate namespace from all input graphs. Omits unrelated predicates and graph names. For MTW 1.8.0 annual updates, use `rdf update --backup` with the full RDF dump from `mtw backup`; see the [CLI reference](../../docs/cli.md#commands). |

`YYYY-MM-DD` in generated filenames is the run date, not the MeSH data year.
Use `mtw tools COMMAND --help` for options. Check the [CLI exit codes](../../docs/cli.md).
Check output existence, nonempty content, RDF validity, and expected records.
The extractor can produce an empty file when no inactive records are found.
An empty supplement does not need to be loaded. The old default filename was
`mesh_inactive_new.nt`; use `--out mesh_inactive_new.nt` if an existing procedure
requires that filename.
The inactive downloader has no year selector. Review its live endpoint output
against the selected data year and source namespace.
Before NLM publishes the new RDF release, use the previous full backup and
`deleted_mh.txt` with `extract-deleted` without `--current-source`.
No new-year RDF source is required for this early extraction.
After the matching release is available,
use `get-inactive` with that official source. Follow the separate
[inactive-record preparation paths](../../docs/rdf.md#3-prepare-optional-inactive-records)
for commands, current-source checks, and merging. Resolve overlapping subjects
before merging historical and fresh supplements.

## Current source

`extract-deleted --current-source FILE` is optional. Use it when the matching
new-year English RDF is available and the recovered supplement will be combined
with that RDF. Supply the authoritative English source for that release.
The option does not download a source, detect deletions, or select a year.

Before the new RDF release is available, omit this option. Use the MTW full
backup and `deleted_mh.txt` alone. After publication, select the matching new-year
English RDF as the current source. Newly deleted records can still be active in
the previous-year backup.

When a current source is supplied, all historical outgoing triples for subjects
present in that source are omitted. Links from retained obsolete records to
those subjects remain. For example, an obsolete record can still link to a
concept whose label and preferred term come from the current source.
An explicitly active current subject that the backup or report identifies as
inactive causes extraction to fail. Check the source year and report before
retrying.

If the current source already includes a reviewed fresh NLM inactive supplement,
use that combined file to filter additional backup recovery. This gives both
current inputs precedence over the historical backup. Use the filtered supplement
from this extraction for the merge. See the
[preparation guide](../../docs/rdf.md#3-prepare-optional-inactive-records) for the
two release-dependent workflows.

## Extended UMLS TSV input

Use a `.txt` or `.txt.gz` input filename. The converter rejects other plain-text extensions. Check that the generated output contains the expected records.

`mtw tools trx2nt` requires these columns in order:

```text
DescriptorUI  ConceptUI  Language  TermType  String  TermUI  ScopeNote  Tree  Created  Relation  ParentCUI
```

Use tabs as separators. A header starting with `DescriptorUI` is optional.
Keep empty columns. The implementation uses the supplied `langCode` for output
language tags and does not use `Language`, `TermUI`, or `Tree` to create triples.
Source resource IRIs use the fixed unversioned NLM MeSH namespace. Review any
mapping needed for a versioned English source before loading converted output.
Supply `Relation` and `ParentCUI` for custom concept `PEP` rows.
Review main headings (`MH`), preferred terms (`PEP`), and entry terms (`ET`) in
the resulting RDF. Complete editorial review before loading the converted data.

## Examples

Run only the tools needed for the chosen workflow. Paths are examples:

```text
mtw tools update-ns mesh.nt.gz "http://id.nlm.nih.gov/mesh/<YEAR>/" http://id.nlm.nih.gov/mesh/ mesh-unversioned.nt.gz
mtw tools get-inactive
mtw tools extract-deleted old-mesh.nq.gz
mtw tools extract-deleted old-mesh.nq.gz deleted_mh.txt --out mesh_inactive_early.nt
mtw tools extract-deleted old-mesh.nq.gz deleted_mh.txt --current-source mesh.nt.gz --out mesh_inactive_backup.nt
mtw tools trx2nt trans_only_extended.txt fr http://id.mesh.fr/ --out translation
```

The first example changes source identifiers. Use it only when the reviewed
workflow requires an unversioned source namespace. Keep a versioned source and
select the matching `SOURCE_NS` when that is the intended dataset model.
