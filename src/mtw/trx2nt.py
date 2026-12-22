# -*- coding: utf-8 -*-
from pathlib import Path
import datetime
import io
import gzip
import csv
import uuid
from timeit import default_timer as timer

mesh_prefix = "http://id.nlm.nih.gov/mesh/"
mesht_prefix = "http://www.medvik.cz/schema/mesh/vocab/#"

custom_concepts = {}


def procFile(inputFile: str, meshxPrefix: str, outputFile: str, lang_tag: str) -> None:
    if Path(inputFile).suffix not in {".txt", ".gz"}:
        raise ValueError("Use a .txt or gzip-compressed input file")
    custom_concepts.clear()

    t0 = timer()
    startTime = datetime.datetime.strftime(datetime.datetime.now(), "%Y-%m-%d_%H-%M-%S")
    startDate = datetime.datetime.strftime(datetime.datetime.now(), "%Y-%m-%d")

    meshx_prefix = meshxPrefix

    outputFile = outputFile + "-" + lang_tag + "_" + startDate + ".nt.gz"

    print("Started     : ", startTime, "\n")
    print("Input file  : ", inputFile)
    print("Lang code   : ", lang_tag)
    print("mesht       : ", mesht_prefix)
    print("meshx       : ", meshx_prefix)
    print("Output file : ", outputFile)
    print("\n")

    head = "### MeSH translation dataset extracted from NLM UMLS text file ###\n"
    writeOutputGzip(outputFile, head)

    result = parse_file(inputFile, outputFile, meshx_prefix, lang_tag, startDate)
    print("\n", result)

    # endTime = datetime.datetime.strftime(datetime.datetime.now(), '%Y-%m-%d_%H-%M-%S')
    et = "\nElapsed time : " + str((timer() - t0) / 60) + " min\n"
    print(et)


def parse_file(
    inputFile: str, outputFile: str, meshx_prefix: str, lang_tag: str, startDate: str
) -> dict[str, int]:
    result = {}

    recCount = 0
    batch = 0
    bsize = 1000

    docs = []

    print("Processing ...")

    result["LanguageTag"] = lang_tag

    for line in readData(inputFile):

        if recCount == 0 and line[0] == "DescriptorUI":
            # Skip headers if present
            pass
        else:
            recCount += 1
            batch += 1

            docs += getTriples(line, lang_tag, meshx_prefix, startDate)
            # docs += line

            if batch == bsize:
                flushTriples(outputFile, docs)
                batch = 0
                docs = []

    flushTriples(outputFile, docs)
    # for row in docs:
    #     print(row)

    result["rowCount"] = recCount

    print("... DONE!")
    return result


def getTriples(
    line: list[str], lang_tag: str, meshx_prefix: str, startDate: str
) -> list[str]:
    triples = []

    (
        DescriptorUI,
        ConceptUI,
        Language,
        TermType,
        Term,
        TermUI,
        ScopeNote,
        Tree,
        Created,
        Relation,
        ParentCUI,
    ) = line

    not_used = [Language, TermUI, Tree]  # noqa: F841

    csub = mesh_prefix + ConceptUI
    obj = meshx_prefix + str(uuid.uuid4())

    if not Created:
        Created = startDate

    if ConceptUI.startswith("F"):

        if custom_concepts.get(ConceptUI):
            ccid = custom_concepts.get(ConceptUI)
        else:
            ccid = str(uuid.uuid4())
            custom_concepts[ConceptUI] = ccid

        ccsub = meshx_prefix + ccid

        if TermType == "PEP":
            dsub = mesh_prefix + DescriptorUI
            csub = mesh_prefix + ParentCUI

            triples.append(getTriple(dsub, "concept", ccsub))
            triples.append(getTriple(csub, getRelationPredicate(Relation), ccsub))
            triples.append(getTriple(ccsub, "identifier", ConceptUI, literal=True))
            triples.append(getTriple(ccsub, "preferredTerm", obj))

            if ScopeNote:
                triples.append(
                    getTriple(
                        ccsub, "scopeNote", ScopeNote, literal=True, lang_tag=lang_tag
                    )
                )

        elif TermType == "ET":
            triples.append(getTriple(ccsub, "term", obj))

    else:
        if TermType in ["MH", "PEP"]:
            triples.append(getTriple(csub, "preferredTerm", obj))

            if ScopeNote:
                triples.append(
                    getTriple(
                        csub, "scopeNote", ScopeNote, literal=True, lang_tag=lang_tag
                    )
                )

        elif TermType == "ET":
            triples.append(getTriple(csub, "term", obj))

    triples.append(getTriple(obj, "prefLabel", Term, literal=True, lang_tag=lang_tag))
    triples.append(getTriple(obj, "dateCreated", Created, date=True))

    return triples


def getRelationPredicate(Relation: str) -> str:
    if Relation == "RB":
        return "broaderConcept"
    elif Relation == "RN":
        return "narrowerConcept"
    elif Relation == "RO":
        return "relatedConcept"
    else:
        return "narrowerConcept"


def getTriple(
    sub: str,
    pred: str,
    obj: str,
    literal: bool = False,
    date: bool = False,
    lang_tag: str | None = None,
) -> str:
    sub = "<" + sub + ">"
    if literal:
        if lang_tag:
            return sub + getMesht(pred) + '"' + sanitize_input(obj) + '"@' + lang_tag
        else:
            return sub + getMesht(pred) + '"' + sanitize_input(obj) + '"'

    if date:
        return (
            sub
            + getMesht(pred)
            + '"'
            + obj
            + '"^^<http://www.w3.org/2001/XMLSchema#date>'
        )

    return sub + getMesht(pred) + "<" + obj + ">"


def getMesht(predicate: str) -> str:
    return " <" + mesht_prefix + predicate + "> "


def sanitize_input(text: str) -> str:
    t = text.strip()
    t = " ".join(t.split())
    t = t.replace("?", "")
    t = t.replace('"', '\\"')
    return t


def readData(input_file: str) -> list[list[str]]:
    opener = gzip.open if input_file.endswith(".gz") else open
    with opener(input_file, mode="rt", encoding="utf-8") as fh:
        rows = csv.reader(fh, delimiter="\t", quotechar=None)
        return [row for row in rows if row and not row[0].startswith("#")]


def flushTriples(outputFile: str, docs: list[str]) -> None:
    s = io.StringIO()

    for line in docs:
        s.write(line + " .\n")

    writeOutputGzip(outputFile, s.getvalue(), mode="at")
    s.close()


def writeOutputGzip(outputFile: str, fdata: str, mode: str = "wt") -> None:
    with gzip.open(outputFile, mode=mode, encoding="utf-8") as ft:
        ft.write(fdata)
