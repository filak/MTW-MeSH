"""Stream default-graph MTW translations from a Fuseki N-Quads backup."""

import gzip
from pathlib import Path
from typing import TextIO

from rdflib import Dataset, Graph
from rdflib.exceptions import ParserError
from rdflib.graph import DATASET_DEFAULT_GRAPH_ID
from rdflib.plugins.serializers.nt import _nt_row
from rdflib.store import Store
from rdflib.term import Identifier

TRANSLATION_NS = "http://www.medvik.cz/schema/mesh/vocab/#"


class _TranslationStore(Store):
    context_aware = True
    graph_aware = True

    def __init__(self, output: TextIO) -> None:
        super().__init__()
        self.output = output
        self.count = 0

    def add(
        self,
        triple: tuple[Identifier, Identifier, Identifier],
        context: Graph,
        quoted: bool = False,
    ) -> None:
        if context.identifier == DATASET_DEFAULT_GRAPH_ID and str(triple[1]).startswith(
            TRANSLATION_NS
        ):
            self.output.write(_nt_row(triple))
            self.count += 1

    def add_graph(self, graph: Graph) -> None:
        pass

    def remove_graph(self, graph: Graph) -> None:
        pass


def extract_nquads(source: Path, target: Path) -> int:
    """Write translation triples without retaining the source dataset in memory."""
    # Exclusive creation preserves any existing export, including on failure.
    raw = target.open("xb")
    try:
        with raw, gzip.open(raw, "wt", encoding="utf-8") as output:
            store = _TranslationStore(output)
            opener = gzip.open if source.name.lower().endswith(".gz") else open
            with opener(source, "rb") as stream:
                try:
                    Dataset(store=store).parse(source=stream, format="nquads")
                except ParserError as error:
                    raise ValueError(f"Invalid N-Quads backup: {source}") from error
            if not store.count:
                raise ValueError(
                    "Backup contains no default-graph translation predicates"
                )
        return store.count
    except BaseException:
        target.unlink()
        raise
