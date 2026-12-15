# -*- coding: utf-8 -*-
import os
import datetime
import io
import gzip
from timeit import default_timer as timer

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
    writeOutputGzip(outputFile, head)

    result = getSubsetFrom(inputFile, outputFile)
    print("\n", result)

    # endTime = datetime.datetime.strftime(datetime.datetime.now(), '%Y-%m-%d_%H-%M-%S')
    et = "\nElapsed time : " + str((timer() - t0) / 60) + " min\n"
    print(et)


def getSubsetFrom(inputFile, outputFile):

    validate_input(inputFile)
    result = {}
    mesht_pred = " <" + mesht_prefix

    count = 0
    found = 0
    batch = 0

    bsize = 64000

    ext = os.path.splitext(inputFile)[1]
    fext = ext.lower()

    print("Processing ...")

    if fext == ".gz":
        fh = gzip.open(inputFile, mode="rt", encoding="utf-8")
    else:
        fh = open(inputFile, mode="r", encoding="utf-8")

    s = io.StringIO()

    with fh:
        for line in fh:
            count += 1

            if mesht_pred in line:
                found += 1
                batch += 1
                s.write(line)

            if batch == bsize:
                writeOutputGzip(outputFile, s.getvalue(), mode="at")
                batch = 0
                s.close()
                s = io.StringIO()

    writeOutputGzip(outputFile, s.getvalue(), mode="at")
    s.close()

    result["triplesCount"] = count
    result["triplesFound"] = found

    print("... DONE!")
    return result


def writeOutputGzip(outputFile, fdata, mode="wt"):

    with gzip.open(outputFile, mode=mode, encoding="utf-8") as ft:
        ft.write(fdata)
