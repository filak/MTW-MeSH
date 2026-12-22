-- Analyze the duplicate label groups reported by `mtw rdf rebuild-lookup`.
-- Maintained query: src/shared/templates/sql/translation-duplicates.sql.
-- Run against INSTANCE/_data/lookups/<SPARQL_DATASET>.sqlite3.
-- This SELECT uses the stored normalized keys and does not change any data.
-- Multiple references to the same term URI do not constitute a duplicate group.

WITH duplicate_groups AS (
    SELECT
        "group",
        lang,
        "key",
        COUNT(DISTINCT term) AS term_count,
        COUNT(DISTINCT concept) AS concept_count,
        COUNT(DISTINCT descriptor) AS descriptor_count
    FROM terms
    GROUP BY "group", lang, "key"
    HAVING COUNT(DISTINCT term) > 1
)
SELECT
    duplicates."group" AS record_group,
    duplicates.lang AS language,
    duplicates."key" AS comparison_key,
    duplicates.term_count,
    duplicates.concept_count,
    duplicates.descriptor_count,
    matched.label,
    matched.term AS term_uri,
    matched.concept AS concept_uri,
    matched.descriptor AS descriptor_uri,
    matched.preferred
FROM duplicate_groups AS duplicates
JOIN terms AS matched
    ON matched."group" = duplicates."group"
    AND matched.lang = duplicates.lang
    AND matched."key" = duplicates."key"
ORDER BY
    duplicates."group",
    duplicates.lang,
    duplicates."key",
    matched.label,
    matched.descriptor,
    matched.concept,
    matched.term;
