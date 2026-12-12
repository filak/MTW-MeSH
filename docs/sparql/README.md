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
| `stats_year/` | Inspect preferred/nonpreferred concepts and terms for a selected period. | Table results. Review date filters and the source and translation language assumptions before use. |
| `exports/` | Illustrate UMLS, training, and lookup exports. | Inspect selected columns and query form. Use the MTW app's managed exports for the supported publication output. |
| `checks/` | Inspect prefix use and predicate counts in input files. | Table results. Can run offline without a text index when the query uses ordinary RDF patterns. |
| `updates/` | Illustrate direct RDF changes. | Mutates data. Several examples contain placeholders such as `mesh:...`. These are not ready-to-run maintenance scripts. |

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

Examples can contain Czech `cs` labels, the Czech target namespace, old dates,
and sample resource identifiers. Adapt these values to the selected dataset.
Do not assume that every historical example represents current production behavior.

## Update examples

Use the MTW app for normal editorial changes so that workflow and audit handling
remain consistent. Direct SPARQL updates bypass those checks.
Before a separately reviewed repair, stop other writers, take matching backups,
and test the change on a restored copy. Review both the removal and insertion
patterns. Validate record counts, RDF structure, and affected translations after
the change. Keep the query and validation record with the maintenance report.
