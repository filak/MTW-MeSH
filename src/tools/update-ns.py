# -*- coding: utf-8 -*-
import os
import argparse
import datetime
import sys
from pathlib import Path
import re
import gzip
from timeit import default_timer as timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mtw.namespaces import replace_namespaces  # noqa: E402

appname = "mesh-nt-update-ns"
appversion = "1.0.2 22-1-2026"
appdesc = "Update MeSH namespace"
appusage = "Help:   " + appname + ".py -h \n"
appauthor = "Filip Kriz"

# mesh_ns_prefix = 'http://id.nlm.nih.gov/mesh/'


def main():

    print("\n")
    print("********************************************")
    print("*  ", appname, appversion)
    print("********************************************")
    print("*  ", appdesc)
    print("*  ", appusage)
    print("*   Author:  ", appauthor)
    print("********************************************\n")

    parser = argparse.ArgumentParser(
        description=appdesc, prog=appname, usage="%(prog)s inputFile"
    )
    parser.add_argument("inputFile", type=str, help="MeSH N-Triples input file")
    parser.add_argument("ns_old", help="Namespace URI")
    parser.add_argument("ns_new", help="New namespace URI")
    parser.add_argument("outputFile", type=str, help="Output file")
    # parser.add_argument('--add-active', help='Add status active=true triples', action='store_true')

    args, unknown = parser.parse_known_args()

    if unknown:
        print("ERROR : Uknown arguments : ", unknown)
        print("Try : " + appname + ".py -h")

    else:
        inFile = os.path.normpath(args.inputFile)

        if os.path.isfile(inFile):
            getOutput(inFile, args.ns_old, args.ns_new, args.outputFile)
        else:
            print("ERROR : Input file NOT found : ", args.inputFile)


def getOutput(inputFile, ns_old, ns_new, outputFile):

    t0 = timer()
    startTime = datetime.datetime.strftime(datetime.datetime.now(), "%Y-%m-%d_%H-%M-%S")

    print("Started     : ", startTime, "\n")
    print("Input file  : ", inputFile)
    print("NS Old      : ", ns_old)
    print("NS New      : ", ns_new)
    print("Output file : ", outputFile)
    print("\n")

    head = f"### Replaced {ns_old} with {ns_new} ###\n"
    writeOutputGzip(outputFile, head)

    result = updateNS(inputFile, ns_old, ns_new, outputFile)
    print("\n", result)

    # endTime = datetime.datetime.strftime(datetime.datetime.now(), '%Y-%m-%d_%H-%M-%S')
    et = "\nElapsed time : " + str((timer() - t0) / 60) + " min\n"
    print(et)


def updateNS(inputFile, ns_old, ns_new, outputFile):
    print("Processing ... ")
    count = replace_namespaces(
        Path(inputFile),
        Path(outputFile),
        re.compile(re.escape("<" + ns_old)),
        "<" + ns_new,
    )
    print("... DONE!")
    return {"triplesCount": count}


def writeOutputGzip(outputFile, fdata, mode="wt"):

    with gzip.open(outputFile, mode=mode, encoding="utf-8") as ft:
        ft.write(fdata)


if __name__ == "__main__":
    main()
