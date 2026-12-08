"""Statistics and export processing owned by the worker."""

import csv
import datetime
import gzip
import html
import io
import json
import os
import time

import arrow
from pyuca import Collator
from flask import current_app as app
from rdflib.util import from_n3

from shared import sparql
from shared import utils as mtu
from shared.sparql import clearPredicateUri
from shared.utils import (
    getLockFpath,
    getStatsFpath,
    getTempFpath,
    fileOld,
    writeTempLock,
    delTempLock,
    writeJsonFile,
    loadJsonFile,
    normalize_str,
    getLangCodeUmls,
)

coll = Collator()


def refreshStats(stat, force=False):
    interval = None
    lpath = getLockFpath("stats")

    if stat == "all":
        for s in ["initial", "actual"]:
            fpath = getStatsFpath(s)
            if s == "initial":
                if not fpath.is_file() and not lpath.is_file():
                    startStats(s, fpath, lpath)

            elif s == "actual":
                if not lpath.is_file():
                    startStats(s, fpath, lpath, interval=app.config["REFRESH_AFTER"])
    else:
        fpath = getStatsFpath(stat)
        if stat == "actual":
            interval = app.config["REFRESH_AFTER"]
        if not lpath.is_file():
            startStats(stat, fpath, lpath, interval=interval, force=force)


def exportData(export):
    lpath = getLockFpath("stats")
    if not writeTempLock(lpath, export, exclusive=True):
        return

    try:
        _export_data(export, lpath)
    finally:
        delTempLock(lpath)


def _export_data(export, lpath):

    ext_in = "tsv"
    ext_out = "tsv"

    if export in ["training_base", "training_notes"]:
        ext_out = "csv"

    if export in ["umls_all", "umls_raw"]:
        fpath = getTempFpath("umls", ext=ext_in)
        epath = getStatsFpath(export, ext=ext_out)
        exportCsvFile(export, fpath, epath, ext_in=ext_in, ext_out=ext_out)
    else:
        fpath = getTempFpath(export, ext=ext_in)
        resp = _generate_stats(export, fpath, lpath)

        if resp and fpath.is_file():
            epath = getStatsFpath(export, ext=ext_out)
            exportCsvFile(export, fpath, epath, ext_in=ext_in, ext_out=ext_out)


def startStats(stat, fpath, lpath, interval=None, force=False):
    if not writeTempLock(lpath, stat, exclusive=True):
        return False
    try:
        return _generate_stats(stat, fpath, lpath, interval=interval, force=force)
    finally:
        delTempLock(lpath)


def _generate_stats(stat, fpath, lpath, interval=None, force=False):
    if interval and not force and not fileOld(fpath, interval):
        return False
    return not backStatsProcess(fpath, lpath, stat)


def exportLookup(export, params=None):

    if not params:
        params = {}

    lookups = getTempFpath("lookups", ext="json")
    if not lookups.is_file():
        return

    output = ""
    gzip = False

    if export.startswith("js_"):
        output = "json"
        gzip = True

    elif export.startswith("xml_"):
        output = "xml"

    elif export == "marc":
        output = "marc"
        gzip = True
    else:
        return

    lpath = getLockFpath("stats")
    if not writeTempLock(lpath, export, exclusive=True):
        return

    try:
        fpath = getStatsFpath(export, ext=output, params=params)

        if output == "json" and export == "js_elastic":
            data = getLookupJson(lookups, export)
            jdata = getElasticData(data)
            writeJsonFile(fpath, jdata, comp=gzip)

        elif output == "json":
            data = getLookupJson(lookups, export)
            writeJsonFile(fpath, data, comp=gzip)

        elif output == "xml":
            data = getLookupXml(lookups, export)
            writeTextFile(fpath, data, comp=gzip)

        elif output == "marc":
            data = getMarc(lookups, export, params)
            writeTextFile(fpath, data, comp=gzip)
    finally:
        unlocked = delTempLock(lpath)

    return unlocked


def getLookupJson(lookups, export):
    data = {}

    lookup = loadJsonFile(lookups)
    if not lookup:
        return data

    xterms = {}
    if export in ["js_elastic", "js_parsers", "marc"]:
        xdata = getBaseTerms()
        xterms = xdata.get("desc_terms", {})

    data["mesh_year"] = lookup.get("mesh_year", app.config["TARGET_YEAR"])
    data["trx_lang"] = lookup.get("trx_lang", app.config["TARGET_LANG"])
    utc = arrow.utcnow()
    ts = lookup.get("fdate", utc.timestamp)
    data["timestamp"] = str(arrow.get(ts))

    qualifiers = {}
    qualifiers_eng = {}
    qualifiers_trx = {}

    descriptors = {}
    descriptors_eng = {}
    descriptors_trx = {}

    desc_cnt = 0
    qual_cnt = 0

    for item in lookup.get("lookups_base", []):
        dui = item["dui"]

        d = {}
        if not item.get("active") == "false":
            d["active"] = True
            d["eng"] = item.get("den", "")
        else:
            d["active"] = False
            d["eng"] = item.get("den", "").replace("[OBSOLETE]", "").strip()

        if item.get("notrx", "") != "":
            d["notrx"] = True
            d["trx"] = item.get("den", "").replace("[OBSOLETE]", "").strip()
        else:
            d["trx"] = item.get("trx", "")

        dtype = item.get("dtype", "")
        d["dc"] = getDescClass(dtype)

        if item.get("pa"):
            d["pa"] = []
            for pa in item.get("pa", "").split("~"):
                if pa:
                    d["pa"].append(pa)

        terms = []
        terms_all = []
        terms_en = []
        terms_cs = []

        if export == "marc":
            if xterms.get(dui):
                if xterms[dui].get("active", "true") == "true":
                    # terms termsx nterms ntermsx
                    for termtype in ["terms", "termsx", "nterms", "ntermsx"]:
                        if xterms[dui].get(termtype):
                            terms_all += xterms[dui].get(termtype).split("~")
                    terms = list(set(terms_all))

            d["terms"] = []
            for t in terms:
                if t:
                    d["terms"].append(t.replace("[OBSOLETE]", "").strip())

        if export in ["js_elastic", "js_parsers", "marc"]:
            d["cat"] = []
            d["trn"] = []
            trees = item.get("trn", "").split("~")
            for trn in trees:
                if trn:
                    if item.get("active") == "false":
                        if "x" not in d["cat"]:
                            d["cat"].append("x")

                    if trn.startswith("[OBSOLETE]"):
                        trn = trn.replace("[OBSOLETE]", "").strip() + " [OBSOLETE]"

                    d["trn"].append(trn)
                    cat = trn[:1].lower()
                    if cat not in d["cat"]:
                        d["cat"].append(cat)

            # d['xtr'] = []
            cui = item.get("cui")
            if cui:
                d["cui"] = cui
                # d['xtr'].append(cui)

            nlm = item.get("nlm")
            if nlm:
                d["nlm"] = nlm
                # d['xtr'].append(nlm)

            rn = item.get("rn", "0")
            if rn != "0":
                d["rn"] = rn
                # d['xtr'].append(rn)
                if export in ["js_parsers"]:
                    terms_en.append(rn)

            cas = item.get("cas")
            if cas:
                d["cas"] = cas
                # d['xtr'].append(cas)
                if export in ["js_parsers"]:
                    terms_en.append(cas)

            crt = item.get("crt")
            if crt:
                d["crt"] = crt

            est = item.get("est")
            if est:
                d["est"] = est

            last = item.get("last")
            if last:
                d["last"] = last

        if export in ["marc", "js_elastic"]:

            d["btd"] = []
            for t in item.get("btd", "").split("~"):
                if t:
                    d["btd"].append(t)

            d["ntd"] = []
            for t in item.get("ntd", "").split("~"):
                if t:
                    d["ntd"].append(t)

            d["rtd"] = []
            for t in item.get("rtd", "").split("~"):
                if t:
                    d["rtd"].append(t)

        if export in ["js_elastic", "js_parsers"]:
            if xterms.get(dui):
                #  terms nterms    => xtr_en
                for termtype in ["terms", "nterms"]:
                    if xterms[dui].get(termtype):
                        terms_en += xterms[dui].get(termtype).split("~")
                terms_en = list(set(terms_en))

                #  termsx ntermsx  => xtr_cs
                for termtype in ["termsx", "ntermsx"]:
                    if xterms[dui].get(termtype):
                        terms_cs += xterms[dui].get(termtype).split("~")
                terms_cs = list(set(terms_cs))

            terms_en_clean = []
            for t in terms_en:
                terms_en_clean.append(t.replace("[OBSOLETE]", "").strip())

            if terms_en_clean:
                d["xtr_en"] = []

                for t in sorted(terms_en_clean):
                    if t:
                        d["xtr_en"].append(t)

            if terms_cs:
                d["xtr_cs"] = []

                for t in sorted(terms_cs, key=coll.sort_key):
                    if t:
                        d["xtr_cs"].append(t)

        if dui.startswith("D"):
            desc_cnt += 1
            descriptors[dui] = d
            lookup = d["eng"]
            descriptors_eng[lookup] = dui
            if d.get("trx"):
                descriptors_trx[d["trx"]] = dui

        elif dui.startswith("Q"):
            qual_cnt += 1
            qualifiers[dui] = d
            d["id"] = dui
            lookup = d["eng"]
            qualifiers_eng[lookup] = d
            if d.get("trx"):
                qualifiers_trx[d["trx"]] = d

    if export == "js_elastic":
        data["qualifiers"] = dict(sorted(qualifiers.items()))
        data["descriptors"] = dict(sorted(descriptors.items()))

        xdata = getBaseRest()
        data["desc_qualifs"] = xdata.get("desc_qualifs", {})
        data["desc_scr"] = xdata.get("desc_scr", {})
        data["desc_notes"] = xdata.get("desc_notes", {})
        data["desc_use"] = xdata.get("desc_use", {})

    else:
        data["desc_cnt"] = desc_cnt
        data["qual_cnt"] = qual_cnt

        data["qualifiers"] = dict(sorted(qualifiers.items()))
        data["qualifiers_eng"] = dict(sorted(qualifiers_eng.items()))
        data["qualifiers_trx"] = dict(sorted(qualifiers_trx.items()))

        data["descriptors"] = dict(sorted(descriptors.items()))
        data["descriptors_eng"] = dict(sorted(descriptors_eng.items()))
        data["descriptors_trx"] = dict(sorted(descriptors_trx.items()))

    return data


def getElasticData(data):

    descriptors = data.get("descriptors", {})
    qualifiers = data.get("qualifiers", {})
    qualifs = data.get("desc_qualifs", {})
    notes = data.get("desc_notes", {})
    use_instead = data.get("desc_use", {})
    scr = data.get("desc_scr", {})

    resp = []

    for dui in qualifiers:
        item = qualifiers[dui]
        item["db"] = "mesh"
        item["id"] = dui
        item["heading"] = []
        item["heading"].append(item["eng"])
        item["heading"].append(item["trx"])

        # if dui in ["D000071817", "D000098902", "D000098944"]:
        #    pass

        for trn in item.get("trn", []):
            if trn:
                # Add later by running:  grind-data elastic mesh ...
                # resp.append({'index': {'_id': trn, '_index': 'mesht'}})
                resp.append(
                    {
                        "id": dui,
                        "db": "mesht",
                        "trn": trn,
                        "eng": item.get("eng", ""),
                        "trx": item.get("trx", ""),
                        "active": item.get("active", "true"),
                    }
                )

        xnote = notes.get(dui, {})
        resp.append(getElasticDoc(dui, item, qualifiers, xnote))

    for dui in descriptors:
        item = descriptors[dui]
        item["db"] = "mesh"
        item["id"] = dui
        item["heading"] = []
        item["heading"].append(item["eng"])
        item["heading"].append(item["trx"])
        if scr.get(dui):
            item["scr"] = scr.get(dui, [])

        for trn in item.get("trn", []):
            if trn:
                # Add later by running:  grind-data elastic mesh ...
                # resp.append({'index': {'_id': trn, '_index': 'mesht'}})
                resp.append(
                    {
                        "id": dui,
                        "db": "mesht",
                        "trn": trn,
                        "eng": item.get("eng", ""),
                        "trx": item.get("trx", ""),
                        "active": item.get("active", "true"),
                    }
                )

        if qualifs.get(dui):
            qa = []
            qlist = qualifs.get(dui).split("~")
            for q in qlist:
                rel = qualifiers.get(q)
                eng = rel.get("eng")
                r = rel.get("trx", eng) + "~" + eng + "|" + q
                qa.append(r)

            if qa:
                item["qa"] = qa

        # Add later by running:  grind-data elastic mesh ...
        # resp.append({'index': {'_id': dui, '_index': 'mesh'}})

        qua_use = []
        usein = use_instead.get(dui, {})

        if usein:
            ecin = usein.get("qn")
            for qd in sorted(ecin.split("|")):
                parts = qd.split("~")
                q = parts[0]
                qen = qualifiers[q].get("eng", "EMPTY")
                qtr = qualifiers[q].get("trx", "MISSING")

                draw = parts[1]
                dparts = draw.split("Q")
                d = dparts[0]

                den = descriptors[d].get("eng", "EMPTY")
                dtr = descriptors[d].get("trx", "MISSING")

                qout = {}
                qout["qua"] = qtr + "~" + qen + "|" + q

                if len(dparts) == 2:
                    aq = "Q" + dparts[1]
                    aqen = qualifiers[aq].get("eng", "EMPTY")
                    aqtr = qualifiers[aq].get("trx", "MISSING")

                    den += "-" + aqen
                    dtr += "-" + aqtr
                    qout["qal"] = dtr + "~" + den + "|" + draw
                else:
                    qout["dal"] = dtr + "~" + den + "|" + draw

                qua_use.append(qout)

        if qua_use:
            item["qua_use"] = qua_use

        xnote = notes.get(dui, {})
        resp.append(getElasticDoc(dui, item, descriptors, xnote))

    return resp


def getElasticDoc(dui, item, lookup, xnote=None):

    for key in ["pa", "ntd", "btd", "rtd"]:
        if item.get(key):
            rels = []
            for d in item.get(key, []):
                rel = lookup.get(d)
                if rel:
                    eng = rel.get("eng")
                    if eng:
                        r = rel.get("trx", eng) + "~" + eng + "|" + d
                        rels.append(r)
            if rels:
                item[key] = rels

    if xnote:
        del xnote["dui"]
        del xnote["cui"]
        item["notes"] = xnote

    return item


def getBaseTerms():
    data = {}

    npath = getTempFpath("lookups_rest", ext="json")
    xrest = loadJsonFile(npath)
    if not xrest:
        return data

    data["mesh_year"] = xrest.get("mesh_year", app.config["TARGET_YEAR"])
    data["trx_lang"] = xrest.get("trx_lang", app.config["TARGET_LANG"])

    # lookups_terms
    desc_terms = {}

    for item in xrest.get("lookups_terms", []):
        dui = item["dui"]
        desc_terms[dui] = {}
        for k in item:
            desc_terms[dui][k] = item[k]

    data["desc_terms"] = dict(sorted(desc_terms.items()))
    return data


def getBaseRest():
    data = {}

    npath = getTempFpath("lookups_rest", ext="json")
    xrest = loadJsonFile(npath)
    if not xrest:
        return data

    data["mesh_year"] = xrest.get("mesh_year", app.config["TARGET_YEAR"])
    data["trx_lang"] = xrest.get("trx_lang", app.config["TARGET_LANG"])

    # lookups_notes
    # lookups_qualifs
    # lookups_scr
    # lookups_use_instead

    desc_notes = {}
    desc_qualifs = {}
    desc_scr = {}
    desc_use = {}

    for item in xrest.get("lookups_notes", []):
        dui = item["dui"]
        desc_notes[dui] = {}
        for k in item:
            desc_notes[dui][k] = item[k]

    for item in xrest.get("lookups_qualifs", []):
        dui = item["dui"]
        desc_qualifs[dui] = item["qa"]

    for item in xrest.get("lookups_scr", []):
        dui = item["dui"]
        if desc_scr.get(dui):
            desc_scr[dui].append(item)
        else:
            desc_scr[dui] = [item]

    for item in xrest.get("lookups_use_instead", []):
        dui = item["dui"]
        desc_use[dui] = {}
        for k in item:
            desc_use[dui][k] = item[k]

    data["desc_scr"] = dict(sorted(desc_scr.items()))
    data["desc_qualifs"] = dict(sorted(desc_qualifs.items()))
    data["desc_use"] = dict(sorted(desc_use.items()))
    data["desc_notes"] = dict(sorted(desc_notes.items()))

    return data


def getLookupXml(lookups, export, as_string=True):
    data = getLookupJson(lookups, export)

    mesh_year = data.get("mesh_year")
    trx_lang = data.get("trx_lang", "")
    timestamp = data.get("timestamp", "")
    desc_cnt = data.get("desc_cnt", 0)
    qual_cnt = data.get("qual_cnt", 0)

    if not mesh_year:
        return ""

    xml = io.StringIO()

    header = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml.write(header)

    if export == "xml_desc":
        root = "descriptors"
        tag = "d"

    elif export == "xml_qualif":
        root = "qualifiers"
        tag = "q"

    head = (
        '<%s trx_lang="%s" mesh_year="%s" desc_cnt="%d" qual_cnt="%d" timestamp="%s">\n'
        % (root, trx_lang, mesh_year, desc_cnt, qual_cnt, timestamp)
    )
    xml.write(head)

    items = data.get(root)

    for k in sorted(items):
        eng = html.escape(items[k].get("eng", ""))
        trx = html.escape(items[k].get("trx", ""))
        dclass = items[k].get("dc", "-1")

        if items[k].get("active", True) is False:
            line = '<%s id="%s" eng="%s" trx="%s" dclass="%s" active="0" />\n' % (
                tag,
                k,
                eng,
                trx,
                dclass,
            )
        else:
            line = '<%s id="%s" eng="%s" trx="%s" dclass="%s" />\n' % (
                tag,
                k,
                eng,
                trx,
                dclass,
            )
        xml.write(line)

    xml.write("</" + root + ">\n")

    if as_string:
        return xml.getvalue()
    else:
        return xml


def getMarc(lookups, export, params, as_string=True):
    data = getLookupJson(lookups, export)

    mesh_year = data.get("mesh_year")
    if not mesh_year:
        return ""

    descriptors = data.get("descriptors", {})
    qualifiers = data.get("qualifiers", {})
    xdata = getBaseRest()
    qualifs = xdata.get("desc_qualifs", {})
    notes = xdata.get("desc_notes", {})

    timestamp = data.get("timestamp", "")

    if timestamp:
        tsa = arrow.get(timestamp)
    else:
        tsa = arrow.get()

    gen_date = tsa.format("YYYYMMDDHHmmss.S")

    line_pref = "="
    ldr_pref = "LDR  "
    code_pref = "  "
    fw = ""

    treetype = params.get("tree_style")
    ecin = params.get("anglo_style")

    if params.get("line_style") == "line":
        line_pref = ""
        ldr_pref = ""
        code_pref = " "
        fw = " "

    marc = io.StringIO()

    leader = line_pref + ldr_pref + "00000nz##a2200000n##4500\n"
    cnt = 0
    items = data.get("descriptors")

    if ecin == "yes":
        d_items = data.get("descriptors")
        q_items = data.get("qualifiers")
        items = {**d_items, **q_items}
    else:
        items = data.get("descriptors")

    for mid in sorted(items):

        item = items[mid]

        if item.get("active", True):
            cnt += 1
            marc.write(leader)
            marc.write(line_pref + "001" + code_pref + mid + "\n")
            marc.write(
                line_pref + "003" + code_pref + app.config["MARC_LIBCODE"] + "\n"
            )
            marc.write(line_pref + "005" + code_pref + gen_date + "\n")

            xnote = notes.get(mid, {})

            fields = getMarcFields(
                mid,
                item,
                descriptors,
                qualifiers,
                qualifs,
                xnote,
                lp=line_pref,
                cp=code_pref,
                fw=fw,
                treetype=treetype,
                ecin=ecin,
            )
            if fields:
                marc.write(fields + "\n")

            bas = line_pref + "BAS    $a" + fw + "MeSH" + str(mesh_year)
            marc.write(bas + "\n")

            if item.get("trx"):
                translated = "Y"
            elif item.get("notrx"):
                translated = "X"
            else:
                translated = "N"

            msh = (
                line_pref
                + "MSH    $a"
                + fw
                + str(item.get("dc"))
                + fw
                + "$b"
                + fw
                + item.get("cui")
                + fw
                + "$d"
                + fw
                + translated
            )

            if item.get("nlm"):
                msh += fw + "$h" + fw + item.get("nlm")

            if xnote.get("pi"):
                for p in xnote.get("pi").split("~"):
                    msh += fw + "$i" + fw + p

            if xnote.get("on"):
                msh += fw + "$o" + fw + xnote.get("on")

            if xnote.get("pm"):
                msh += fw + "$p" + fw + xnote.get("pm")

            # Remove after moving to 450 field # https://github.com/filak/MTW-MeSH/issues/48
            if item.get("rn"):
                if item.get("rn", "0") != 0:
                    msh += fw + "$r" + fw + item.get("rn")

            # Remove after moving to 450 field # https://github.com/filak/MTW-MeSH/issues/48
            if item.get("cas"):
                msh += fw + "$s" + fw + item.get("cas")

            marc.write(msh + "\n")
            marc.write("\n")

        qa = qualifs.get(mid)
        if item.get("active", True) and qa and ecin == "yes":
            for qui in qa.split("~"):
                cnt += 1
                marc.write(leader)
                marc.write(line_pref + "001" + code_pref + mid + qui + "\n")
                marc.write(
                    line_pref + "003" + code_pref + app.config["MARC_LIBCODE"] + "\n"
                )
                marc.write(line_pref + "005" + code_pref + gen_date + "\n")

                ecin_rec = getEcinRecord(
                    item, mid, qui, qualifiers, lp=line_pref, cp=code_pref, fw=fw
                )

                marc.write(ecin_rec + "\n")
                marc.write("\n")

        # Testing only
        """
        if cnt >= 50:
            if as_string:
                return marc.getvalue()
            else:
                return marc
        """

    if as_string:
        return marc.getvalue()
    else:
        return marc


def getMarcFields(
    dui,
    item,
    descriptors,
    qualifiers,
    qualifs,
    xnote,
    lp="=",
    cp="  ",
    fw="",
    treetype="def",
    ecin="no",
):
    rows = []

    htag, dt, crt = getMarcCommons(item)

    rows.append(lp + "008" + cp + crt + "#n#ancnnbab" + dt + "##########||#ana#####d")
    rows.append(lp + "035    $a" + fw + "(DNLM)" + dui)
    rows.append(
        lp
        + "040    $a"
        + fw
        + app.config["MARC_CATCODE"]
        + fw
        + "$b"
        + fw
        + getLangCodeUmls(app.config["TARGET_LANG"], lower=True)
    )

    if treetype == "def":
        for trn in item.get("trn", []):
            if trn:
                if not trn.startswith("[OBSOLETE]"):
                    trx = "$a" + fw + trn.replace(".", "." + fw + "$x" + fw)
                    rows.append(lp + "072    " + trx)

    heading = item.get("trx", "")
    if heading == "":
        heading = item.get("eng", "")

    if ecin == "yes":
        fx = ""
    else:
        fx = getQualifSubfield(dui, qualifiers, qualifs, fw)

    rows.append(
        lp
        + "1"
        + htag
        + "    $a"
        + fw
        + heading
        + fx
        + fw
        + "$2"
        + fw
        + app.config["MARC_MESHCODE"]
    )

    if xnote.get("cx"):
        rows.append(lp + "360    $i" + fw + xnote.get("cx"))

    # "$wi" & "$a" & descname & "$iUF"
    terms = item.get("terms", [])
    for xt in sorted(terms, key=coll.sort_key):
        xtr = "$w" + fw + "i" + fw + "$a" + fw + xt + fw + "$i" + fw + "UF"
        rows.append(lp + "4" + htag + "    " + xtr)

    # TBD: Add item.rn, item.cas as 450 fields # https://github.com/filak/MTW-MeSH/issues/48

    btd = {}
    btdx = []
    for d in item.get("btd", []):
        if d.startswith("Q"):
            des = qualifiers.get(d)
        else:
            des = descriptors.get(d)
        if des:
            if des.get("active", True) is True:
                trx = des.get("trx")
                if not trx:
                    trx = des.get("eng")

                btd[trx] = d
                btdx.append(trx)

    for x in sorted(btdx, key=coll.sort_key):
        xtr = "$w" + fw + "g" + fw + "$a" + fw + x + fw + "$7" + fw + btd[x]
        rows.append(lp + "5" + htag + "    " + xtr)

    ntd = {}
    ntdx = []
    for d in item.get("ntd", []):
        if d.startswith("Q"):
            des = qualifiers.get(d)
        else:
            des = descriptors.get(d)
        if des:
            if des.get("active", True) is True:
                trx = des.get("trx")
                if not trx:
                    trx = des.get("eng")

                ntd[trx] = d
                ntdx.append(trx)

    for x in sorted(ntdx, key=coll.sort_key):
        xtr = "$w" + fw + "h" + fw + "$a" + fw + x + fw + "$7" + fw + ntd[x]
        rows.append(lp + "5" + htag + "    " + xtr)

    rtd = {}
    rtdx = []
    for d in item.get("rtd", []):
        if d.startswith("Q"):
            des = qualifiers.get(d)
        else:
            des = descriptors.get(d)
        if des:
            des = descriptors.get(d)
            if des.get("active", True) is True:
                trx = des.get("trx")
                if not trx:
                    trx = des.get("eng")

                rtd[trx] = d
                rtdx.append(trx)

    for x in sorted(rtdx, key=coll.sort_key):
        xtr = (
            "$w"
            + fw
            + "i"
            + fw
            + "$a"
            + fw
            + x
            + fw
            + "$i"
            + fw
            + "RT"
            + fw
            + "$7"
            + fw
            + rtd[x]
        )
        rows.append(lp + "5" + htag + "    " + xtr)

    pa = {}
    pax = []
    for d in item.get("pa", []):
        des = descriptors.get(d)
        if des:
            if des.get("active", True) is True:
                trx = des.get("trx")
                if not trx:
                    trx = des.get("eng")

                pa[trx] = d
                pax.append(trx)

    for x in sorted(pax, key=coll.sort_key):
        xtr = (
            "$w"
            + fw
            + "i"
            + fw
            + "$a"
            + fw
            + x
            + fw
            + "$i"
            + fw
            + "PA"
            + fw
            + "$7"
            + fw
            + pa[x]
        )
        rows.append(lp + "5" + htag + "    " + xtr)

    an = xnote.get("an")
    if not an:
        an = xnote.get("an")
    if an:
        anot = "$a" + fw + an + fw
        rows.append(lp + "667    " + anot)

    scn = xnote.get("scnt", xnote.get("scn"))
    if scn:
        scnf = "$i" + fw + scn + fw
        rows.append(lp + "680    " + scnf)

    if treetype == "daw":
        for trn in item.get("trn", []):
            if trn:
                if not trn.startswith("[OBSOLETE]"):
                    trx = "$a" + fw + trn + fw
                    rows.append(lp + "686    " + trx)

    hn = xnote.get("hn")
    if not hn:
        hn = xnote.get("hn")

    if hn:
        hist = "$a" + fw + hn + fw
        rows.append(lp + "688    " + hist)

    # =750  /2$aCalcimycin$7D000001
    #  750 /2 $a Calcimycin $7 D000001

    rows.append(
        lp
        + "7"
        + htag
        + cp
        + " 2"
        + fw
        + "$a"
        + fw
        + item.get("eng", "")
        + fw
        + "$7"
        + fw
        + dui
    )

    return "\n".join(rows)


def getQualifSubfield(dui, qualifiers, allowed_qualifs, fw):
    qa = allowed_qualifs.get(dui)
    if not qa:
        return ""

    qui_list = qa.split("~")
    qn_list = []
    qualifs = ""

    for qui in qui_list:
        qualif = qualifiers.get(qui)
        qn = qualif.get("trx", "")
        if qn == "":
            qn = qualif["eng"]

        qn_list.append(qn)

    for qn in sorted(qn_list, key=coll.sort_key):
        qualifs += fw + "$x" + fw + qn

    return qualifs


def getEcinRecord(item, dui, qui, qualifiers, lp="=", cp="  ", fw=""):
    rows = []

    htag, dt, crt = getMarcCommons(item)

    rows.append(lp + "008" + cp + crt + "#n#ancnnbab" + dt + "##########||#ana#####d")
    rows.append(
        lp
        + "040    $a"
        + fw
        + app.config["MARC_CATCODE"]
        + fw
        + "$b"
        + fw
        + getLangCodeUmls(app.config["TARGET_LANG"], lower=True)
    )

    heading = item.get("trx", "")
    if heading == "":
        heading = item.get("eng", "")

    qualif = qualifiers.get(qui)
    qn = qualif.get("trx", qualif["eng"])

    rows.append(
        lp
        + "1"
        + htag
        + "    $a"
        + fw
        + heading
        + fw
        + "$x"
        + fw
        + qn
        + fw
        + "$2"
        + fw
        + app.config["MARC_MESHCODE"]
    )

    if item.get("eng"):
        rows.append(
            lp
            + "7"
            + htag
            + cp
            + " 2"
            + fw
            + "$a"
            + fw
            + item["eng"]
            + fw
            + "$x"
            + fw
            + qualif["eng"]
            + fw
            + "$7"
            + fw
            + dui
            + qui
        )

    return "\n".join(rows)


def getMarcCommons(item):
    htag = "50"
    dt = "a"

    if item.get("dc") == "1":  # 150 - topical
        htag = "50"
    elif item.get("dc") == "2":  # 155 - publ
        htag = "55"
        dt = "b"
    elif item.get("dc") == "3":  # 150 - checktag
        htag = "50"
    elif item.get("dc") == "4":  # 151 - geo
        htag = "51"
        dt = "d"
    elif item.get("dc") == "0":  # 150 - qualifiers
        htag = "50"

    crt = item.get("crt", "000000")
    crt = crt.replace("-", "")
    crt = crt[2:8]

    return (htag, dt, crt)


def backStatsProcess(fpath, lpath, stat):
    now = time.time()

    data = {}
    data["fdate"] = now
    data["date"] = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M")
    data["stat"] = stat
    data["mesh_year"] = app.config["TARGET_YEAR"]
    data["trx_lang"] = app.config["TARGET_LANG"]

    templates = []
    output = "json"
    gzip = False
    data_text = ""

    if stat == "initial":
        template_subdir = "stats/"
        templates = [
            "descriptor",
            "meshv_pref",
            "meshv_nonPref",
            "meshv_scopeNote",
            "mesht_pref",
            "mesht_nonPref",
            "mesht_concept",
            "mesht_concept_terms",
            "mesht_scopeNote",
            "mesht_concept_scopeNote",
        ]

    elif stat == "actual":
        template_subdir = "stats/"
        templates = [
            "mesht_pref",
            "mesht_nonPref",
            "mesht_concept",
            "mesht_concept_terms",
            "mesht_scopeNote",
            "mesht_concept_scopeNote",
        ]

    elif stat == "duplicates":
        template_subdir = "stats/"
        templates = ["check_duplicates"]

    elif stat == "umls":
        output = "tsv"
        template_subdir = "exports/"
        templates = ["umls"]

    elif stat in ["training_base"]:
        output = "tsv"
        template_subdir = "exports/"
        templates = ["training_base"]

    elif stat in ["training_notes"]:
        output = "tsv"
        template_subdir = "exports/"
        templates = ["training_notes"]

    elif stat == "lookups":
        template_subdir = "exports/"
        templates = ["lookups_base"]
        gzip = True

    elif stat == "lookups_rest":
        template_subdir = "exports/"
        templates = [
            "lookups_notes",
            "lookups_qualifs",
            "lookups_scr",
            "lookups_terms",
            "lookups_use_instead",
        ]
        gzip = True

    for t in templates:
        resp = sparql.getSparqlData(template_subdir + t, output=output)

        if resp:
            if stat in ["umls", "training_base", "training_notes"]:
                data_text = resp
            else:
                parsed = parseSparqlStats(resp, t)
                if parsed.get("data"):
                    data[t] = parsed.get("data")
                else:
                    return "PARSER_ERROR"
        else:
            return "NORESPONSE"

    if output == "json":
        writeJsonFile(fpath, data, comp=gzip)
    else:
        writeTextFile(fpath, data_text, comp=gzip)

    if stat in ["lookups", "lookups_rest"]:
        tpath = getTempFpath(stat)
        writeJsonFile(tpath, data)


def writeTextFile(fpath, data, comp=False, stream=False):
    if comp:
        with gzip.open(str(fpath) + ".gz", mode="wt", encoding="utf-8") as ft:
            if stream:
                # TBD
                data.close()
            else:
                ft.writelines(data)
                data = {}
    else:
        with open(str(fpath), mode="w", encoding="utf-8") as ft:
            if stream:
                # TBD
                data.close()
            else:
                ft.writelines(data)
                data = {}


def writeNDJson(fpath, data, comp=False):
    err_msg = ""
    s = io.StringIO()
    try:
        for o in data:
            s.write(json.dumps(o, sort_keys=True) + "\n")
        s.write("\n")

    except Exception as err:
        err_msg = "  Dumping data to JSON : " + fpath + " : " + str(err)

    try:
        if comp:
            with gzip.open(str(fpath) + ".gz", mode="wt", encoding="utf-8") as ft:
                ft.write(s.getvalue())
        else:
            with open(str(fpath), mode="w", encoding="utf-8") as ft:
                ft.write(s.getvalue())

    except Exception as err:
        err_msg += "  Writing file (NDJson) : " + fpath + " : " + str(err)

    finally:
        s.close()
        data = {}

    return err_msg


def writeOutputGzip(fpath, data, mode="wt"):
    with gzip.open(str(fpath) + ".gz", mode=mode, encoding="utf-8") as ft:
        ft.write(data)


def writeOutputGzipCsv(fpath, lines, mode="wt", delimiter="\t"):
    with gzip.open(str(fpath) + ".gz", mode=mode, encoding="utf-8", newline="") as ft:
        writer = csv.writer(ft, delimiter=delimiter, doublequote=True, quoting=1)
        writer.writerows(lines)


def getDescClass(dtype):
    dtype_dict = {
        "Qualifier": "0",
        "TopicalDescriptor": "1",
        "PublicationType": "2",
        "CheckTag": "3",
        "GeographicalDescriptor": "4",
    }
    return dtype_dict.get(dtype, "-1")


def exportCsvFile(export, inputFile, outputFile, ext_in="tsv", ext_out="tsv"):

    ext = os.path.splitext(inputFile)[1]
    fext = ext.lower()

    delimiter_in = "\t"
    delimiter_out = "\t"

    if ext_in == "csv":
        delimiter_in = ","

    if ext_out == "csv":
        delimiter_out = ","

    if export == "umls":
        # ?dui  ?cui  ?lang  ?tty  ?str  ?tui  ?scn
        cols = "DescriptorUI,ConceptUI,Language,TermType,String,TermUI,ScopeNote".split(
            ","
        )

    elif export in ["umls_all", "umls_raw"]:
        # ?status ?tstatus  ?dui  ?cui  ?lang  ?tty  ?str  ?tui  ?scn
        cols = "Dstatus,Tstatus,DescriptorUI,ConceptUI,Language,TermType,String,TermUI,ScopeNote".split(
            ","
        )

    elif export in ["training_base"]:
        cols = [
            "tt",
            "dui",
            "cui",
            "den",
            "trx",
            "terms",
            "termsx",
            "nterms",
            "ntermsx",
            "trns",
        ]

    elif export in ["training_notes"]:
        cols = ["tt", "dui", "cui", "label", "note", "trns"]

    writeOutputGzipCsv(outputFile, [cols], mode="wt", delimiter=delimiter_out)

    if fext == ".gz":
        fh = gzip.open(str(inputFile), mode="rt", encoding="utf-8")
    else:
        fh = open(str(inputFile), mode="r", encoding="utf-8")

    docs = []
    with fh:
        next(fh, None)  # Skip the SPARQL result header.
        for line in fh:
            row = clearQuotes(line.rstrip("\r\n").split(delimiter_in))
            if row[1] == "false":
                continue
            if export not in ["umls_all", "umls_raw"]:
                if row[0] == "false":
                    continue
                row = row[2:]
            docs.append(
                [
                    normalize_str(value, skip_normalization=export == "umls_raw")
                    for value in row
                ]
            )

    writeOutputGzipCsv(outputFile, docs, mode="at", delimiter=delimiter_out)


def clearQuotes(row: list[str]) -> list[str]:
    """Decode each RDF literal without changing text inside other fields."""
    cleaned = []
    for item in row:
        if item.startswith('"'):
            cleaned.append(str(from_n3(item)))
        elif item in ("true^^xsd:boolean", "false^^xsd:boolean"):
            cleaned.append(item.removesuffix("^^xsd:boolean"))
        else:
            cleaned.append(item)
    return cleaned


def parseSparqlStats(data, template):
    metadata = {}
    hits_cnt = 0

    if template in ["check_duplicates"]:
        metadata["data"] = []
        for row in data["results"]["bindings"]:
            hits_cnt += 1
            vals = []
            vals.append(row["trx"].get("value", ""))
            vals.append(row["ttype"].get("value", ""))
            vals.append(row["cnt"].get("value", ""))
            metadata["data"].append(vals)

        metadata["hits_cnt"] = hits_cnt

    elif template in [
        "lookups_base",
        "lookups_notes",
        "lookups_qualifs",
        "lookups_scr",
        "lookups_terms",
        "lookups_use_instead",
    ]:
        metadata["data"] = []
        items = data["head"]["vars"]
        for row in data["results"]["bindings"]:
            hits_cnt += 1
            vals = {}
            for item in items:
                if row.get(item):
                    val = row[item].get("value", "")
                    if row[item].get("type") == "uri":
                        val = clearPredicateUri(val)
                    if item in [
                        "trx",
                        "scnt",
                        "tan",
                        "tcx",
                        "thn",
                        "termsx",
                        "ntermsx",
                    ]:
                        vals[item] = mtu.normalize_str(val)
                    else:
                        vals[item] = val
            metadata["data"].append(vals)

        metadata["hits_cnt"] = hits_cnt

    else:
        metadata["data"] = {}
        for row in data["results"]["bindings"]:
            if row.get("p"):
                p = row["p"]["value"]
                if row["p"]["type"] == "uri":
                    p = clearPredicateUri(p)
            else:
                p = "count"

            metadata["data"][p] = int(row["count"]["value"])

    return metadata
