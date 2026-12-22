"""Web application utilities."""

from mtw.locking import exclusive, LockBusy, shared
from shared import sparql as shared_sparql
import datetime
import hashlib
import diff_match_patch as dmp_module
import json
import uuid
from contextlib import contextmanager
from collections import Counter
from collections.abc import Iterator
from functools import reduce
from urllib import parse as uparse
from flask import abort, current_app as app
from application.modules import sparql
from application.modules.database import getUserData
from shared.auth import genApiHeaders, getReqHost
from shared.utils import getLockFpath, normalize_str
from shared.term_lookup import comparison_key


@contextmanager
def edit_lock(name: str, busy: str) -> Iterator[None]:
    """Serialize a web edit across threads and processes sharing TEMP_DIR."""
    try:
        with exclusive(getLockFpath(name)):
            yield
    except LockBusy:
        abort(409, busy)


@contextmanager
def editing() -> Iterator[None]:
    try:
        with shared(getLockFpath("maintenance")):
            if getLockFpath("lockdb").exists():
                abort(403)
            yield
    except LockBusy:
        abort(409, "Maintenance is changing. Try again later.")


@contextmanager
def concept_identifier_lock() -> Iterator[None]:
    with edit_lock("cpid", "Concept identifier allocation is busy. Try again later."):
        yield


@contextmanager
def proposal_lock(apid: str) -> Iterator[None]:
    """Use one lock name for each valid proposal UUID."""
    try:
        identifier = str(uuid.UUID(apid))
    except ValueError:
        abort(400, "Invalid proposal identifier.")
    if identifier != apid.lower():
        abort(400, "Invalid proposal identifier.")
    with edit_lock(
        f"proposal_{identifier}", "Another reviewer is processing this proposal."
    ):
        yield


@contextmanager
def concept_edit_lock(uri: str) -> Iterator[None]:
    """Keep edits and automatic rollback of one concept from overlapping."""
    key = hashlib.sha256(uri.encode("utf-8")).hexdigest()
    with edit_lock(
        f"concept_{key}", "Another edit is in progress. Reload the concept."
    ):
        yield


def getCookieDomain(server_name):
    if server_name:
        parts = server_name.split(":")
        return parts[0]
    else:
        return "127.0.0.1"


def get_uparams(userid):
    uparams = get_uparams_skeleton()
    if userid != 0:
        udata = getUserData(userid=userid)
        params = udata["params"]
        if params:
            uparams = json.loads(params)

    return uparams


def get_uparams_skeleton():
    params = {}
    params["selected_check"] = []
    params["selected"] = {}
    return params


def get_locked_by(userid, uname):
    return str(userid) + "___" + str(uname)


def getFpathDate(fpath):
    return datetime.datetime.fromtimestamp(fpath.stat().st_mtime).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def loadTextFile(fpath):
    try:
        with open(str(fpath), mode="r", encoding="utf-8") as text_file:
            return text_file.read()
    except Exception as err:  # noqa: F841
        return ""


def deep_get(dictionary, keys, default=None):
    return reduce(
        lambda d, key: d.get(key, default) if isinstance(d, dict) else default,
        keys.split("."),
        dictionary,
    )


def sanitize_input(text, normalize=True):
    t = text.strip()
    if t:
        t = " ".join(t.split())
        if normalize:
            t = normalize_str(t)
    return t


def sanitize_text_query(text):
    t = text.strip()
    if t:
        t = " ".join(t.split())
    return t


def valid_counter(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    count, issued, concepts = (
        data.get(key) for key in ("cpid_count", "issued", "issued_for")
    )
    return (
        isinstance(count, int)
        and not isinstance(count, bool)
        and count >= 0
        and all(
            isinstance(items, list)
            and all(isinstance(x, str) and x for x in items)
            and len(set(items)) == len(items)
            for items in (issued, concepts)
        )
        and len(issued) == len(concepts)
        and count >= len(issued)
    )


def getCui(concept):
    if concept == "NEW":
        new_cui = str(uuid.uuid4())
        return new_cui
    else:
        con = concept.replace(app.config["SOURCE_NS"], "")
        con = con.replace(app.config["TARGET_NS"], "")
        return con


def get_dui_labels(f, action, with_values=True):
    if with_values:
        result = {}
    else:
        result = []

    for key in f.keys():
        for value in f.getlist(key):
            items = key.split("___")

            if len(items) > 1:
                it = items[0]
                sub = items[1]

                if sub == action:
                    if with_values:
                        result.update({it: value})
                    else:
                        result.append(it)
    return result


def getParamsForAudit(dui, concept, cui):
    con = concept.replace(app.config["SOURCE_NS"], "mesh:")
    con = con.replace(app.config["TARGET_NS"], "meshx:")

    concept_data = shared_sparql.getSparqlData("concepts_terms", query=dui, concept=con)
    if not concept_data:
        return {}
    concept_orig = sparql.parseConcept(concept_data)

    # pp.pprint(concept_orig)

    citem = concept_orig["concepts"].get(cui)

    return concept_snapshot(citem, cui)


def concept_snapshot(citem: dict | None, cui: str) -> dict:
    par = {"cui": cui}
    if citem:
        par["active"] = citem.get("active", True)
        par["label"] = citem["label"]
        par["rel"] = citem.get("rel", "")
        par["terms"] = citem["terms"]["target"]
        par["sourceNote"] = citem.get("sourceNote", "")

        if citem.get("cpid"):
            par["cpid"] = citem["cpid"]

        if citem.get("ntx"):
            par["ntx"] = True
        else:
            par["ntx"] = False

        if citem.get("dateDeleted"):
            par["dateDeleted"] = citem.get("dateDeleted")

        if citem.get("scne"):
            par["scne"] = citem.get("scne")
        if citem.get("scnt"):
            par["scnt"] = citem.get("scnt")
        if citem.get("tnote"):
            par["tnote"] = citem.get("tnote")

    return par


def revision(snapshot: dict) -> str:
    fields = dict(
        snapshot,
        terms=sorted(
            snapshot.get("terms", []), key=lambda t: json.dumps(t, sort_keys=True)
        ),
    )
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def concept_revision(item: dict) -> str:
    return revision(concept_snapshot(item, item["cui"]))


def getAuditDict(audit_list):
    con_dict = {}

    for item in audit_list:
        cui = item["opid"]

        if not con_dict.get(cui):
            con_dict[cui] = []

        if item["params"] != "":
            params = json.loads(item["params"])
            item.pop("params", None)
            item["params"] = params
        else:
            item["params"] = {}

        con_dict[cui].append(item)

    return con_dict


def getAuditDetail(event, params):
    detail = ""

    if event == "insert_concept":
        detail = params["new"]["terms"][0].get("prefLabel")

    elif event == "update_concept":
        label_old = params["old"].get("label")
        label_new = params["new"].get("label")

        if label_old and label_old != label_new:
            detail = label_new
        else:
            if params["old"].get("rel") == "preferredConcept":
                pref_label_old = ""

                if params["old"].get("terms"):
                    pref_label_old = params["old"]["terms"][0].get("prefLabel")

                pref_label_new = params["new"]["terms"][0].get("prefLabel")

                if not pref_label_old:
                    detail = "NEW => " + pref_label_new
                elif pref_label_old != pref_label_new:
                    detail = pref_label_new
                else:
                    detail = "nonPref/trxNote updated"
            else:
                detail = "nonPref/rel/trxNote updated"

    elif event == "set_notrx":
        detail = "NOT_TRX"

    elif event == "delete_concept":
        detail = "DELETED"

    elif event == "purge_concept":
        detail = "PURGED"

    return detail


def filter_duplicate_terms(
    terms: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[str]]:
    """Skip every repeated submitted label, ignoring case but preserving accents."""
    keys = [
        (
            comparison_key(term["prefLabel"])
            if term.get("operation") != "delete" and term.get("prefLabel")
            else None
        )
        for term in terms
    ]
    counts = Counter(key for key in keys if key is not None)
    accepted = []
    duplicates = []
    for term, key in zip(terms, keys):
        if key is not None and counts[key] > 1:
            duplicates.append(term["prefLabel"])
        else:
            accepted.append(term)
    return accepted, duplicates


def has_unique_preferred_term(
    previous: list[dict[str, str]], terms: list[dict[str, str]]
) -> bool:
    """Check that accepted operations leave exactly one nonempty preferred term."""
    preferred = {
        term["rt"]
        for term in previous
        if term.get("ttype") == "B" and term.get("prefLabel")
    }
    for term in terms:
        preferred.discard(term["turi"])
        if (
            term["operation"] != "delete"
            and term["rel"] == "preferredTerm"
            and term.get("prefLabel")
        ):
            preferred.add(term["turi"])
    return len(preferred) == 1


def getTermList(f, concept, dui):
    dform = {}
    tlist = []
    term_list = []

    for key in f.keys():
        for value in f.getlist(key):
            items = key.split("___")

            if len(items) > 1:
                it = items[0]
                sub = items[1].replace("?", "")

                if dform.get(it):
                    dform[it][sub] = sanitize_input(value)
                else:
                    tlist.append(it)
                    dform[it] = {}
                    dform[it][sub] = sanitize_input(value)
            else:
                dform[key] = sanitize_input(value)

    for it in tlist:

        dterm = dform[it]
        dterm["concept"] = concept

        if not dform.get("prefTermNew"):
            pass
        else:
            if dform["prefTermNew"] == dterm["rowid"]:
                dterm["rel"] = "preferredTerm"
            else:
                dterm["rel"] = "term"

            if dterm["prefLabel"] == "":
                dterm["operation"] = "delete"
            else:
                dterm["operation"] = "upsert"

            if dterm["lexicalTag"] == "NON":
                dterm.pop("lexicalTag")

            if dterm.get("turi"):
                dterm.pop("rowid")
                term_list.append(dterm)

            elif dterm["prefLabel"] != "":
                dterm["turi"] = app.config["TARGET_NS"] + str(uuid.uuid4())
                dterm["operation"] = "insert"
                dterm.pop("rowid")
                term_list.append(dterm)

    return term_list


def encodeMeshRdfQuery(query):
    return uparse.quote_plus(query, safe="<>")


def getTreeQuery(top, tn=None):

    query = []
    # roots = app.config['MESH_TREE']

    if top in ("B", "E", "H"):
        query.append(top + "0?")
    else:
        query.append(top + "0?")
        query.append(top + "1?")
        query.append(top + "2?")

    if top in ("K", "L", "M", "Z"):
        query.append(top + "01.???")

    if tn:
        query.append(tn)
        query.append(tn + ".???")

        parts = tn.split(".")
        branch = []
        for p in parts:
            if len(p) != 3:
                return
            branch.append(p)
            query.append((".").join(branch) + ".???")

    if query:
        q = (" OR ").join(query)
        return q


def getLangTag(lang_code):
    lang_dict = {
        "cze": "cs",
        "fre": "fr",
        "ger": "de",
        "ita": "it",
        "nor": "no",
        "por": "pt",
        "scr": "hr",
        "spa": "es",
    }
    return lang_dict.get(lang_code, "xx")


def formatDescView(dview):
    # TBD
    return


def cleanDescView(dview):
    out = ""
    count = 0

    if not dview:
        return "Error in the view"

    for line in dview.split("\n"):
        count += 1
        if count > 1:
            line = (
                line.replace("http://id.nlm.nih.gov/mesh/vocab#", "")
                .replace("http://www.w3.org/2000/01/rdf-schema#", "")
                .replace("http://www.w3.org/1999/02/22-rdf-syntax-ns#", "")
            )
            line = line.replace("http://www.medvik.cz/schema/mesh/vocab/#", "*** ")
            line = line.replace("http://aaa", "")
            line = line.replace('"', "")
            line = line.replace("<", "")
            line = line.replace(">", ":")
            line = line.strip()

            if line.startswith("type:"):
                if "MeSH TopicalDescriptor" in line:
                    pass
                elif "MeSH GeographicalDescriptor" in line:
                    pass
                elif "MeSH PublicationType" in line:
                    pass
                elif "MeSH CheckTag" in line:
                    pass
                elif "MeSH Qualifier" in line:
                    pass
                elif line:
                    out += line + "\n"
            else:
                if line:
                    out += line + "\n"
    return out


def getDiff(old, new):
    dmp = diff_match_patch()
    diff = dmp.diff_main(old, new, checklines=True)
    return dmp.diffHtml(diff)


def callWorker(export=None, stat=None, force=False, params=None):
    worker = app.config["WORKER_HOST"].strip("/")
    endpoint = None

    if stat:
        endpoint = worker + "/refresh_stats/" + stat
    elif export:
        endpoint = worker + "/export_data/" + export

    if force:
        endpoint += "?force=1"

    bauth = app.config.get("API_AUTH_BASIC", None)
    headers = genApiHeaders(data=getReqHost())

    if endpoint:
        future = app.extensions["mtw_worker_requests"].post(
            endpoint, headers=headers, auth=bauth, json=params, timeout=(5, 600)
        )
        logger = app.logger

        def completed(task):
            if task.cancelled():
                return
            try:
                with task.result() as response:
                    if not response.ok or response.text.strip() != "OK":
                        logger.warning(
                            "Worker did not complete the requested operation"
                        )
            except Exception as error:
                logger.warning("Worker request failed (%s)", type(error).__name__)

        future.add_done_callback(completed)


class diff_match_patch(dmp_module.diff_match_patch):
    def diffHtml(self, diffs):
        """Convert a diff array into a pretty HTML report.
        Args:
          diffs: Array of diff tuples.
        Returns:
          HTML representation.
        """
        html = []
        for op, data in diffs:
            text = (
                data.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\n", "<br>")
            )
            if op == self.DIFF_INSERT:
                html.append('<span class="text-success"><ins>%s</ins></span>' % text)
            elif op == self.DIFF_DELETE:
                html.append('<span class="text-warning"><del>%s</del></span>' % text)
            elif op == self.DIFF_EQUAL:
                html.append("<span>%s</span>" % text)

        return "".join(html)
