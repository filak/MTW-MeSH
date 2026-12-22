from collections import Counter
from collections.abc import Iterator

from SPARQLWrapper import SPARQLWrapper, TURTLE, JSON, POST
import logging
import time
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from rdflib import Graph, Literal, URIRef
from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm

from mtw.progress import progress

LOG = logging.getLogger("mtw.get_inactive")

PREFIXES = """
PREFIX meshv: <http://id.nlm.nih.gov/mesh/vocab#>
"""
MAX_SUBJECTS = 1000
MAX_BATCH_TRIPLES = 9000


def fetch_inactive_subjects(
    endpoint_url: str, after: str | None = None, limit: int = MAX_SUBJECTS
) -> list[tuple[URIRef, int]]:
    """Fetch ordered inactive resource URIs and their expected triple counts."""
    if not 1 <= limit <= MAX_SUBJECTS:
        raise ValueError(f"The resource page limit must be 1 to {MAX_SUBJECTS}.")
    cursor_filter = (
        f"FILTER(STR(?s) > {Literal(after).n3()})" if after is not None else ""
    )
    query = (
        PREFIXES
        + "SELECT ?s (COUNT(*) AS ?n) WHERE { "
        + f"?s meshv:active false . {cursor_filter} ?s ?p ?o . "
        + f"}} GROUP BY ?s ORDER BY STR(?s) LIMIT {limit}"
    )
    sparql = SPARQLWrapper(endpoint_url)
    sparql.setQuery(query)
    sparql.setReturnFormat(JSON)
    sparql.setMethod(POST)
    sparql.setTimeout(60)
    result = sparql.query().convert()
    subjects = []
    for row in result["results"]["bindings"]:
        if row["s"]["type"] != "uri":
            raise RuntimeError(
                "An inactive resource has no URI; cannot advance cursor."
            )
        subjects.append((URIRef(row["s"]["value"]), int(row["n"]["value"])))
    if len(subjects) > limit:
        raise RuntimeError("The endpoint exceeded the resource page limit.")
    return subjects


def fetch_rdf_batch(endpoint_url: str, subjects: list[URIRef]) -> Graph:
    """Fetch complete triples for an explicit resource batch using POST."""
    values = " ".join(subject.n3() for subject in subjects)
    query = (
        PREFIXES
        + "CONSTRUCT { ?s ?p ?o } WHERE { "
        + f"VALUES ?s {{ {values} }} "
        + "?s meshv:active false . ?s ?p ?o . }"
    )
    sparql = SPARQLWrapper(endpoint_url)
    sparql.setQuery(query)
    sparql.setReturnFormat(TURTLE)
    sparql.setMethod(POST)
    sparql.setTimeout(60)

    result = sparql.query().convert()
    if isinstance(result, Graph):
        return result
    return Graph().parse(data=result, format="turtle")


def count_matching_totals(endpoint_url: str) -> tuple[int, int]:
    """Return inactive resource and triple counts; fail if unavailable."""
    count_query = PREFIXES + """
    SELECT (COUNT(DISTINCT ?s) AS ?subjects) (COUNT(*) AS ?triples)
    WHERE {
      ?s meshv:active false .
      ?s ?p ?o .
    }
    """

    sparql = SPARQLWrapper(endpoint_url)
    sparql.setQuery(count_query)
    sparql.setReturnFormat(JSON)
    sparql.setMethod(POST)
    sparql.setTimeout(60)

    with progress(LOG, "Counting inactive RDF resources and triples"):
        result = sparql.query().convert()
        row = result["results"]["bindings"][0]
        subjects, triples = int(row["subjects"]["value"]), int(row["triples"]["value"])
        if subjects < 0 or triples < subjects or (subjects == 0 and triples != 0):
            raise RuntimeError("The endpoint returned invalid inactive RDF totals.")
        return subjects, triples


def _batches(
    subjects: list[tuple[URIRef, int]],
) -> Iterator[list[tuple[URIRef, int]]]:
    batch = []
    triples = 0
    for subject, count in subjects:
        if count <= 0 or count > MAX_BATCH_TRIPLES:
            raise RuntimeError(
                f"Inactive resource {subject} has {count} triples; "
                f"the supported range is 1 to {MAX_BATCH_TRIPLES}."
            )
        if triples + count > MAX_BATCH_TRIPLES:
            yield batch
            batch, triples = [], 0
        batch.append((subject, count))
        triples += count
    if batch:
        yield batch


def retrieve_all_rdf(
    endpoint: str,
    output_file: str | Path,
    *,
    limit: int = MAX_SUBJECTS,
    delay: float = 1.0,
) -> None:
    output_file = Path(output_file)
    if output_file.exists():
        LOG.info("Using existing inactive RDF file; download skipped: %s", output_file)
        print(f"Using existing file: {output_file}. Skipping download.")
        return
    if not 1 <= limit <= MAX_SUBJECTS or delay < 0:
        raise ValueError(
            f"The resource page limit must be 1 to {MAX_SUBJECTS} "
            "and the delay nonnegative."
        )

    initial_totals = count_matching_totals(endpoint)
    print(
        f"Total matching resources: {initial_totals[0]}. "
        f"Total matching triples: {initial_totals[1]}"
    )
    time.sleep(delay)
    cursor = None
    total_fetched = 0
    total_subjects = 0
    temporary_path = None
    try:
        with (
            logging_redirect_tqdm(),
            NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=output_file.parent,
                prefix=f".{output_file.name}.",
                suffix=".part",
                delete=False,
            ) as f,
            tqdm(
                total=initial_totals[1],
                unit="triple",
                dynamic_ncols=True,
                ascii=True,
                disable=None,
            ) as pbar,
        ):
            temporary_path = Path(f.name)
            while True:
                LOG.info(
                    "Downloading inactive RDF resource page: after=%s, limit=%s",
                    cursor,
                    limit,
                )
                subjects = fetch_inactive_subjects(endpoint, cursor, limit)
                time.sleep(delay)
                if not subjects:
                    break
                for subject, _ in subjects:
                    if cursor is not None and str(subject) <= cursor:
                        raise RuntimeError(
                            "Inactive resource URIs are not strictly increasing."
                        )
                    cursor = str(subject)
                for batch in _batches(subjects):
                    expected = dict(batch)
                    graph = fetch_rdf_batch(endpoint, list(expected))
                    actual = Counter(subject for subject, _, _ in graph)
                    if actual != expected:
                        raise RuntimeError(
                            "Inactive RDF batch does not match expected "
                            "per-resource triple counts."
                        )
                    # N-Triples is valid Turtle without per-page prefix declarations.
                    f.write(graph.serialize(format="nt"))
                    total_fetched += len(graph)
                    total_subjects += len(batch)
                    LOG.info(
                        "Downloaded %s triples of %s (%s resources)",
                        total_fetched,
                        initial_totals[1],
                        total_subjects,
                    )
                    pbar.update(len(graph))
                    time.sleep(delay)

            final_totals = count_matching_totals(endpoint)
            if initial_totals != final_totals:
                raise RuntimeError("Inactive RDF totals changed during the download.")
            if (total_subjects, total_fetched) != initial_totals:
                raise RuntimeError(
                    f"Expected {initial_totals[0]} resources and "
                    f"{initial_totals[1]} triples, received {total_subjects} "
                    f"resources and {total_fetched} triples. The download is incomplete."
                )

        # Close the temporary file before renaming it on Windows.
        temporary_path.replace(output_file)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    print(f"\nFinished. Total triples written: {total_fetched}")
    LOG.info("Inactive RDF saved: %s (%s triples)", output_file, total_fetched)


def main(output_file: str | Path | None = None) -> int:
    endpoint_url = "https://id.nlm.nih.gov/mesh/sparql"

    if output_file is None:
        from mtw.paths import instance_directory, rdf_input_path

        output_file = rdf_input_path("mesh_inactive.ttl", instance_directory())
    output_file_path = Path(output_file)

    if output_file_path.exists():
        LOG.info(
            "Using existing inactive RDF file; download skipped: %s", output_file_path
        )
        print(f"Using existing file: {output_file_path}. Skipping download.")
        return 0
    else:
        proceed = (
            input(
                f"Query & download the inactive MeSH triples from {endpoint_url} ? (y/n):  "
            )
            .strip()
            .lower()
        )
        if proceed not in ("y", "yes"):
            LOG.info("Inactive RDF download cancelled")
            print("Aborted.")
        else:
            try:
                output_file_path.parent.mkdir(parents=True, exist_ok=True)
                with progress(LOG, f"Downloading inactive RDF to {output_file_path}"):
                    retrieve_all_rdf(
                        endpoint_url,
                        output_file_path,
                    )
            except Exception as exc:
                LOG.error(
                    "Inactive RDF download failed (%s): %s", type(exc).__name__, exc
                )
                print(f"Download failed: {exc}", file=sys.stderr)
                return 1

            print(f"Output: {output_file_path}")
    return 0
