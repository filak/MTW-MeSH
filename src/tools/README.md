# Standalone RDF tools

Use `mtw tools` from the installed Python package or `mtw.exe tools` on Windows.
Run `mtw tools --help` to list commands. No tool reads the MTW instance configuration
or requires the database, worker, or Fuseki. A new inactive download requires NLM access.
Relative input and output paths start in the current directory.

Use the management [CLI reference](../../docs/cli.md) for managed backup, restore,
and RDF preparation. Use [native RDF tasks](../../docs/rdf.md) for complete procedures.
For dataset selection and editorial decisions, use the
[wiki](https://github.com/filak/MTW-MeSH/wiki/Loading-MeSH-datasets).

Work on copies in a staging directory. Retain the original inputs. Use new output
names or directories for each run. Some tools overwrite their output files.
Validate generated RDF with Jena `riot --validate` and check its contents before
loading it. A success message alone does not establish complete data coverage.

## Tool reference

| Tool | Purpose and input | Arguments | Output and limits |
| --- | --- | --- | --- |
| `mtw tools update-ns` | Replace a URI prefix in plain or gzip-compressed N-Triples. | `inputFile ns_old ns_new outputFile` | Writes gzip content to the explicit output path. Use a `.gz` suffix. This is a line-based prefix replacement, not a general RDF migration. Review identifier changes separately. |
| `mtw tools get-inactive` | Fetch inactive records from the fixed NLM SPARQL endpoint. | No CLI arguments. Confirm the interactive prompt for a new download. | Writes `mesh_inactive.ttl` in the current directory. An existing file is reused without validation. Delete it to download again. Uses the original unordered CONSTRUCT query with LIMIT/OFFSET pages of 1,000 triples. An ordered version of this query stops at offset 10,000 on NLM. New downloads use a temporary file until completion. Failures remove the temporary file and return exit code 1. The final count must match the initial count when available. Review coverage before use; unordered pagination does not guarantee a consistent snapshot. |
| `mtw tools extract-deleted` | Extract inactive source records from a gzip N-Triples backup and `deleted_mh.txt`. | `meshrdf deleted [--out FILE]` | Writes plain N-Triples; default `mesh_inactive_new.nt` in the current directory. Requires a tab-separated report with `Language`, `DescriptorUI`, `ConceptUI`, and `String` columns; selects `ENG` rows. The source namespace is fixed to unversioned NLM MeSH. Reads the archive once. Writes selected triples in input order, then appends inactive markers. Memory use depends on the report and the current RDF line, not the extracted triple count. Requires one N-Triples statement per line; N-Quads is not supported. Replaces the destination only after success. Failures remove the temporary file and return exit code 1. |
| `mtw tools trx2nt` | Convert extended UMLS translation TSV, plain or gzipped, into translation RDF. | `inputFile langCode meshxPrefix [--out PREFIX]` | Writes `PREFIX-LANGUAGE_YYYY-MM-DD.nt.gz`; default prefix `mesh-trx`. Requires the 11 columns below in order. Match `langCode` and `meshxPrefix` to `TARGET_LANG` and `TARGET_NS`. Generates new UUIDs for translated resources. Do not use conversion as an identity-preserving backup. |
| `mtw tools nt2trx` | Legacy utility to extract MTW translation predicates from plain or gzipped N-Triples. | `inputFile [--out PREFIX]` | Writes `PREFIX_YYYY-MM-DD.nt.gz`; default prefix `mtw-trx`. Selects the fixed `http://www.medvik.cz/schema/mesh/vocab/#` predicate namespace. Does not preserve a complete dataset, named graphs, or unrelated predicates. Use reviewed N-Triples input. Rejects `.nq` and `.nq.gz` before output creation. For MTW 1.8.0 annual updates, use `translation.nt.gz` from `mtw backup`; see the [CLI reference](../../docs/cli.md#commands). |

`YYYY-MM-DD` in generated filenames is the run date, not the MeSH data year.
Use `mtw tools COMMAND --help` for options. Check the [CLI exit codes](../../docs/cli.md).
Check output existence, nonempty content, RDF validity, and expected records.
The inactive downloader has no year selector. Review its live endpoint output
against the selected data year and source namespace.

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
the resulting RDF. Conversion is not a substitute for editorial review.

## Examples

Run only the tools needed for the chosen workflow. Paths are examples:

```text
mtw tools update-ns mesh.nt.gz http://id.nlm.nih.gov/mesh/2026/ http://id.nlm.nih.gov/mesh/ mesh-unversioned.nt.gz
mtw tools get-inactive
mtw tools extract-deleted old-mesh.nt.gz deleted_mh.txt --out inactive-2026.nt
mtw tools trx2nt trans_only_2026_extended.txt fr http://id.mesh.fr/ --out translation
```

The first example changes source identifiers. Use it only when the reviewed
workflow requires an unversioned source namespace. Keep a versioned source and
select the matching `SOURCE_NS` when that is the intended dataset model.
