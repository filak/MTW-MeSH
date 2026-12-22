"""SPARQL query execution and common query helpers."""

from contextlib import closing
import re
from timeit import default_timer as timer
import requests
from flask import render_template
from flask import current_app as app
from shared import utils as mtu
from shared.sparql_terms import choice, language, literal, object_type
from werkzeug.exceptions import BadRequest


def getSparqlData(
    template,
    query="",
    show="",
    status="",
    top="",
    tn="",
    concept="",
    otype="Descriptor",
    output="json",
    slang=None,
    lang=None,
    scr=None,
    qtp=None,
    key=None,
    cache=None,
):

    t0 = timer()
    object_type(otype)
    if template == "tree-browse":
        if top and not re.fullmatch(r"[A-Z]", top):
            raise BadRequest("Invalid MeSH tree category")
        if tn and not re.fullmatch(r"[A-Z][0-9]{2}(?:\.[0-9]{3})*", tn):
            raise BadRequest("Invalid MeSH tree number")
    for value, allowed in (
        (show, {"all", "translated", "todo", "scn", "ntx", "notpref"}),
        (status, {"all", "active", "revised", "deleted", "new", "notpref"}),
        (slang, {"all", "source", "target"}),
        (scr, {"yes", "no"}),
        (qtp, {"def", "all", "notes"}),
    ):
        if value:
            choice(value, allowed)

    if key and cache:
        if cache.get(key):
            return cache.get(key)

    toptn = ""
    if tn:
        toplist = tn.split(".")
        if len(toplist) > 1:
            toptn = (".").join(toplist[:-1])
        else:
            toptn = toplist[0]

    lang_umls = ""
    if not lang:
        lang = app.config["TARGET_LANG"]
    language(lang)

    lang_umls = mtu.getLangCodeUmls(lang)

    sparql = render_template(
        "sparql/" + template + ".sparql",
        query=query,
        otype=otype,
        show=show,
        status=status,
        top=top,
        tn=tn,
        toptn=toptn,
        concept=concept,
        lang=lang,
        lang_umls=lang_umls,
        slang=slang,
        scr=scr,
        qtp=qtp,
    )

    app.logger.debug(sparql)

    endpoint = mtu.getSparqlEndpoint()

    if output in ["tsv", "csv", "json"]:
        endpoint += "?format=" + output

    headers = {"Content-Type": "application/sparql-query; charset=utf-8"}
    # headers = {"Content-Type": "application/sparql-query; charset=utf-8", "Accept-Encoding": "gzip"}

    try:
        with closing(
            requests.post(
                endpoint, headers=headers, data=sparql.encode("utf-8"), timeout=600
            )
        ) as r:
            r.raise_for_status()
            show_elapsed(t0, tag="result ready: " + template)
            if r.status_code == 200:
                if output == "json":
                    resp = r.json()
                    if key:
                        cache.set(key, resp)
                    return resp
                else:
                    resp = r.text
                    if key:
                        cache.set(key, resp)
                    return resp

    except requests.exceptions.RequestException as err:
        app.logger.error(
            "%s \n\n %s \n\n %s \n\n %s", endpoint, template, query, str(err)
        )

    except Exception as err:
        app.logger.error(f"[getSparqlData] {err}")


def show_elapsed(begin, tag=""):

    elapsed = timer() - begin

    app.logger.debug(f"Elapsed: {elapsed:.3f} {tag}")

    return elapsed


def cleanQuery(query: str) -> str:
    """Return a complete RDF literal; templates must not add quotation marks."""
    return literal(query)


def clearPredicateUri(p):
    p = p.replace(app.config["SOURCE_NS"], "")
    p = p.replace("vocab#", "")
    p = p.replace("http://www.w3.org/2000/01/rdf-schema#", "")
    p = p.replace("http://www.w3.org/1999/02/22-rdf-syntax-ns#", "")
    p = p.replace(app.config["TRX_NS_VOCAB"], "")
    return p
