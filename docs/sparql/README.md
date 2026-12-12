# SPARQL examples

These are reference and diagnostic queries. The app and worker use maintained
Jinja templates in `src/shared/templates/sparql/`. Editing an example here does
not change the running application's query.

Use the [public RDF model](https://github.com/filak/MTW-MeSH/wiki/RDF-MTW-Data-model)
for namespace and predicate meanings. Use [RDF tasks](../rdf.md) to prepare and
serve a dataset.

## Choose an example

| Location | Purpose | Expected result and preparation |
| --- | --- | --- |
| Top-level `query_*.sparql` | Browse trees; inspect descriptors, concepts, translated views, search, differences, and custom concepts. | Inspect the query form for rows or an RDF graph. Replace sample identifiers, namespaces, language tags, and search values. Text queries require the prepared Jena text index. |
| `stats/` | Inspect predicate counts, translation coverage, missing preferred terms, and duplicate labels. | Usually table results. Compare counts only between datasets with matching scope, namespace, and year. |
| `stats_year/` | Compare source and translated term counts for preferred/nonpreferred concepts. | Table results for the selected dataset. These queries have no date filter and include records with `meshv:active false`. |
| `exports/` | Illustrate UMLS, training, and lookup exports. | Inspect selected columns and query form. Use the MTW app's managed exports for the supported publication output. |
| `checks/` | Inspect prefix use and predicate counts in input files. | Table results. Can run offline without a text index when the query uses ordinary RDF patterns. |
| `updates/` | Illustrate direct RDF changes. | Mutates data. Replace sample identifiers and values before a reviewed repair. |

## Relationship to current templates

Examples with a `# Template:` header use the named template with concrete sample
values. They use Czech (`cs`), `http://mesh.medvik.cz/link/` as `TARGET_NS`, and
the unversioned NLM namespace as `SOURCE_NS`. Replace these values with the
selected instance settings. Keep the query structure aligned with the named
template when you change an example.

| Examples | Maintained templates in `src/shared/templates/sparql/` |
| --- | --- |
| `query_descriptor.sparql`, `query_concepts_terms.sparql` | `descriptor.sparql`, `concepts_terms.sparql` |
| `query_descriptor_out.sparql` | `descriptor_view.sparql` with `official=false` |
| `query_descriptor_view_trx.sparql`, `query_descriptor_view_ag.sparql` | `descriptor_view_trx.sparql`, `descriptor_view_ag.sparql` |
| `query_tree.sparql`, `query_tree-browse.sparql`, `query_search.sparql` | `tree.sparql`, `tree-browse.sparql`, `search.sparql`; selected options appear in the example headers |
| `query_custom_concepts_dump.sparql` | `reports/todo_customConcepts.sparql` |
| `stats/query_check_*.sparql` | `reports/todo_duplicates.sparql`, `todo_duplicates_eng.sparql`, `todo_prefTermMissing.sparql` |
| `exports/umls_*.sparql` | `exports/umls.sparql`; `MH`, `PEP`, and `ET` examples select one branch; `all` includes all branches |
| `exports/training_*.sparql`, `exports/lookups_*.sparql` | Matching export templates; `lookups_base_notes`, `lookups_base_qualifs`, and `lookups_base_scr` use `lookups_notes`, `lookups_qualifs`, and `lookups_scr` |
| `updates/update_*.sparql` | `updates/note.sparql`; `update_term.sparql` uses the term `upsert` branch of `updates/concept.sparql` |

The structured descriptor example returns concept and term rows. The MTW app
groups these rows for its YAML view. Source and target terms keep separate IDs.
Concept examples include target-language `sourceNote` and `scopeNote` values.
Note update examples replace only the selected language. The term update example
replaces one existing term and its relation. It preserves `dateCreated` and sets
`dateUpdated`. It does not illustrate term insertion or deletion.

Other examples are independent diagnostics. This includes descriptor comparisons,
raw concept output, predicate counts, file checks, `stats_year/` summaries, and
`updates/remove_original.sparql`. They have no direct production template
equivalent. Review their scope before use. Production statistics do not require
an explicit `meshv:active true` triple. An absent active flag counts as active
in templates that calculate record status.

## Read-only execution

Review the query before execution. Use a restored evaluation dataset first.
For an offline check, with Jena commands available on `PATH`:

```text
arq --query=docs/sparql/checks/count_predicates.rq --data=mesh.nt.gz
```

Expect rows containing predicates and counts. Use the actual input filename.
For a running prepared dataset, submit read queries to
`http://127.0.0.1:3030/mesh/query` with a SPARQL client or the local development
Fuseki UI. The complete Docker installation has no administration UI by default.
Do not open raw TDB files while Fuseki is running.

Independent diagnostics can contain old dates and sample resource identifiers.
Adapt these values to the selected dataset. The search and tree browse examples
use `USE_PROP_LISTS=true`. Use the same setting as the prepared Jena text index.

## Update examples

Use the MTW app for normal editorial changes so that workflow and audit handling
remain consistent. Direct SPARQL updates bypass those checks.
Before a separately reviewed repair, stop other writers, take matching backups,
and test the change on a restored copy. Review both the removal and insertion
patterns. Validate record counts, RDF structure, and affected translations after
the change. Keep the query and validation record with the maintenance report.
