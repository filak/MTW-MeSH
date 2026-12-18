# -*- coding: utf-8 -*-
import os
import datetime
import gzip
import io
from timeit import default_timer as timer

from pathlib import Path
from mtw.files import staged
from mtw.rdf_io import write_triples

mesht_prefix = "http://www.medvik.cz/schema/mesh/vocab/#"


def validate_input(input_file: str | os.PathLike[str]) -> None:
    if str(input_file).lower().endswith((".nq", ".nq.gz")):
        raise ValueError(
            "N-Quads input is not supported. Use N-Triples (.nt or .nt.gz). "
            "For MTW 1.8.0 annual updates, use translation.nt.gz from mtw backup."
        )


def getSubset(inputFile, outputFile):

    validate_input(inputFile)
    t0 = timer()
    startTime = datetime.datetime.strftime(datetime.datetime.now(), "%Y-%m-%d_%H-%M-%S")
    startDate = datetime.datetime.strftime(datetime.datetime.now(), "%Y-%m-%d")

    outputFile = outputFile + "_" + startDate + ".nt.gz"

    print("Started     : ", startTime, "\n")
    print("Input file  : ", inputFile)
    print("mesht       : ", mesht_prefix)
    print("Output file : ", outputFile)
    print("\n")

    head = "### MeSH translation dataset extracted from Fuseki backup dump ###\n"
    with staged(Path(outputFile)) as pending:
        result = getSubsetFrom(
            inputFile, str(pending), gzip_filename=Path(outputFile).stem, header=head
        )
    print("\n", result)

    # endTime = datetime.datetime.strftime(datetime.datetime.now(), '%Y-%m-%d_%H-%M-%S')
    et = "\nElapsed time : " + str((timer() - t0) / 60) + " min\n"
    print(et)


def getSubsetFrom(
    inputFile: str | os.PathLike[str],
    outputFile: str | os.PathLike[str],
    *,
    gzip_filename: str | None = None,
    header: str = "",
) -> dict[str, int]:

    validate_input(inputFile)
    with (
        open(outputFile, "ab") as raw,
        gzip.GzipFile(
            filename=gzip_filename if gzip_filename is not None else outputFile,
            fileobj=raw,
            mode="wb",
        ) as compressed,
        io.TextIOWrapper(compressed, encoding="utf-8") as output,
    ):
        output.write(header)
        return write_triples(
            Path(inputFile),
            output,
            lambda triple: triple if str(triple[1]).startswith(mesht_prefix) else None,
        )


def writeOutputGzip(outputFile, fdata, mode="wt"):

    with gzip.open(outputFile, mode=mode, encoding="utf-8") as ft:
        ft.write(fdata)
