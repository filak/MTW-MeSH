# Standalone RDF tools

Run source tools from the matching repository root with
Python 3.12 and the runtime dependencies installed. For example:

```powershell
python src/tools/update-ns.py --help
```

Windows packages provide the corresponding executables in `tools/`.
The developer build reads `src/tools/` and writes `dist/tools/`.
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
| `update-ns.py` | Replace a URI prefix in plain or gzip-compressed N-Triples. | `inputFile ns_old ns_new outputFile` | Writes gzip content to the explicit output path. Use a `.gz` suffix. This is a line-based prefix replacement, not a general RDF migration. Review identifier changes separately. |
| `mesh-get-inactive.py` | Fetch inactive records from the fixed NLM SPARQL endpoint. | No CLI arguments. Confirm the interactive prompt for a new download. | Source execution writes `mesh_inactive.ttl` beside the script in `src/tools/`. An existing file is reused without validation. Delete it to download again. Uses the original unordered CONSTRUCT query with LIMIT/OFFSET pages of 1,000 triples. An ordered version of this query stops at offset 10,000 on NLM. New downloads use a temporary file until completion. Failures remove the temporary file and return exit code 1. The final count must match the initial count when available. Review coverage before use; unordered pagination does not guarantee a consistent snapshot. |
| `mesh-extract-deleted.py` | Extract inactive source records from a gzip N-Triples backup and `deleted_mh.txt`. | `meshrdf deleted [--out FILE]` | Writes plain N-Triples; default `mesh_inactive_new.nt` in the current directory. Requires a tab-separated report with `Language`, `DescriptorUI`, `ConceptUI`, and `String` columns; selects `ENG` rows. The source namespace is fixed to unversioned NLM MeSH. Reads the archive once. Writes selected triples in input order, then appends inactive markers. Memory use depends on the report and the current RDF line, not the extracted triple count. Requires one N-Triples statement per line; N-Quads is not supported. Replaces the destination only after success. Failures remove the temporary file and return exit code 1. |
| `mesh-trx2nt.py` | Convert extended UMLS translation TSV, plain or gzipped, into translation RDF. | `inputFile langCode meshxPrefix [--out PREFIX]` | Writes `PREFIX-LANGUAGE_YYYY-MM-DD.nt.gz`; default prefix `mesh-trx`. Requires the 11 columns below in order. Match `langCode` and `meshxPrefix` to `TARGET_LANG` and `TARGET_NS`. Generates new UUIDs for translated resources. Do not use conversion as an identity-preserving backup. |
| `mesh-nt2trx.py` | Legacy utility to extract MTW translation predicates from plain or gzipped N-Triples. | `inputFile [--out PREFIX]` | Writes `PREFIX_YYYY-MM-DD.nt.gz`; default prefix `mtw-trx`. Selects the fixed `http://www.medvik.cz/schema/mesh/vocab/#` predicate namespace. Does not preserve a complete dataset, named graphs, or unrelated predicates. Use reviewed N-Triples input. Rejects `.nq` and `.nq.gz` before output creation. For MTW 1.8.0 annual updates, use `translation.nt.gz` from `mtw backup`; see the [CLI reference](../../docs/cli.md#commands). |
| `mesh-xml2trx.py` | Convert a legacy MeSH translation XML file, plain or gzipped. | `inputFile meshxPrefix [--out PREFIX]` | Writes `PREFIX_YYYY-MM-DD.nt.gz`; default prefix `mesh-trx`. This is a legacy-format converter. Review input compatibility and output language/identifiers before use. Prefer a full dataset restore for an existing MTW installation. |

`YYYY-MM-DD` in generated filenames is the run date, not the MeSH data year.
Except for the inactive downloader, use `--help` to display the tool's parser
options. Legacy tools can print an error without a reliable nonzero exit code.
Check output existence, nonempty content, RDF validity, and expected records.
The inactive downloader has no year selector. Review its live endpoint output
against the selected data year and source namespace.

## Extended UMLS TSV input

Use a `.txt` or `.txt.gz` input filename. A plain `.tsv` filename is not read by
the converter. Check that the generated output contains the expected records.

`mesh-trx2nt` requires these columns in order:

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
python src/tools/update-ns.py mesh2026.nt.gz http://id.nlm.nih.gov/mesh/2026/ http://id.nlm.nih.gov/mesh/ mesh-unversioned.nt.gz
python src/tools/mesh-get-inactive.py
python src/tools/mesh-extract-deleted.py old-mesh.nt.gz deleted_mh.txt --out inactive-2026.nt
python src/tools/mesh-trx2nt.py trans_only_2026_extended.txt fr http://id.mesh.fr/ --out translation
python src/tools/mesh-xml2trx.py legacy-translation.xml http://id.mesh.fr/ --out legacy-translation
```

The first example changes source identifiers. Use it only when the reviewed
workflow requires an unversioned source namespace. Keep a versioned source and
select the matching `SOURCE_NS` when that is the intended dataset model.
