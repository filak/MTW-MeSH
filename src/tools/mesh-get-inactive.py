from SPARQLWrapper import SPARQLWrapper, TURTLE, JSON
import time
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from rdflib import Graph
from tqdm import tqdm

INACTIVE_QUERY = """
PREFIX meshv: <http://id.nlm.nih.gov/mesh/vocab#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
CONSTRUCT { ?s ?p ?o }
WHERE {
    ?s meshv:active "false"^^xsd:boolean .
    ?s ?p ?o .
}
"""


def fetch_rdf_page(
    endpoint_url: str, base_query: str, limit: int = 100, offset: int = 0
) -> Graph:
    """Use NLM's working unordered CONSTRUCT pagination."""
    # ORDER BY makes NLM truncate this query at offset 10,000.
    paginated_query = f"{base_query.strip()}\nLIMIT {limit} OFFSET {offset}"

    sparql = SPARQLWrapper(endpoint_url)
    sparql.setQuery(paginated_query)
    sparql.setReturnFormat(TURTLE)
    sparql.setTimeout(60)

    result = sparql.query().convert()
    if isinstance(result, Graph):
        return result
    return Graph().parse(data=result, format="turtle")


def count_matching_triples(endpoint_url: str) -> int | None:
    count_query = """
    PREFIX meshv: <http://id.nlm.nih.gov/mesh/vocab#>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

    SELECT (COUNT(*) AS ?tripleCount)
    WHERE {
      ?s meshv:active "false"^^xsd:boolean .
      ?s ?p ?o .
    }
    """

    sparql = SPARQLWrapper(endpoint_url)
    sparql.setQuery(count_query)
    sparql.setReturnFormat(JSON)
    sparql.setTimeout(60)

    try:
        result = sparql.query().convert()
        count_str = result["results"]["bindings"][0]["tripleCount"]["value"]
        return int(count_str)
    except Exception as e:
        print(f"Error fetching triple count: {e}")
        return None


def retrieve_all_rdf(
    endpoint: str,
    query: str,
    output_file: str | Path,
    total_triples: int | None = None,
    limit: int = 100,
    delay: float = 1.0,
) -> None:
    output_file = Path(output_file)
    if output_file.exists():
        print(f"Using existing file: {output_file}. Skipping download.")
        return
    if limit <= 0 or delay < 0:
        raise ValueError("The page limit must be positive and the delay nonnegative.")

    offset = 0
    total_fetched = 0
    temporary_path = None
    try:
        with (
            NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=output_file.parent,
                prefix=f".{output_file.name}.",
                suffix=".part",
                delete=False,
            ) as f,
            tqdm(total=total_triples, unit="triple", dynamic_ncols=True) as pbar,
        ):
            temporary_path = Path(f.name)
            while True:
                graph = fetch_rdf_page(endpoint, query, limit=limit, offset=offset)
                if not graph:
                    break

                # N-Triples is valid Turtle and avoids per-page prefix declarations.
                f.write(graph.serialize(format="nt"))
                total_fetched += len(graph)
                pbar.update(len(graph))
                offset += limit
                time.sleep(delay)

            if total_triples is not None and total_fetched != total_triples:
                raise RuntimeError(
                    f"Expected {total_triples} triples, received {total_fetched}. "
                    "The download is incomplete or the endpoint data changed."
                )

        # Close the temporary file before renaming it on Windows.
        temporary_path.replace(output_file)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    print(f"\nFinished. Total triples written: {total_fetched}")


def main() -> int:
    endpoint_url = "https://id.nlm.nih.gov/mesh/sparql"
    script_dir = Path(__file__).resolve().parent

    output_file_path = script_dir / "mesh_inactive.ttl"

    if output_file_path.exists():
        print(f"Using existing file: {output_file_path}. Skipping download.")
        return 0
    else:
        sparql_query = INACTIVE_QUERY

        proceed = (
            input(
                f"Query & download the inactive MeSH triples from {endpoint_url} ? (y/n):  "
            )
            .strip()
            .lower()
        )
        if proceed not in ("y", "yes"):
            print("Aborted.")
        else:
            print("Counting total triples...")
            total = count_matching_triples(endpoint_url)

            if total is not None:
                print(f"Total matching triples: {total}")
            else:
                print("Proceeding without total count...")

            try:
                retrieve_all_rdf(
                    endpoint_url,
                    sparql_query,
                    output_file_path,
                    total_triples=total,
                    limit=1000,
                )
            except Exception as exc:
                print(f"Download failed: {exc}", file=sys.stderr)
                return 1

            print(f"Output: {output_file_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
