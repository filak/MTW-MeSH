# -*- coding: utf-8 -*-
"""
Routes & pages
"""

from shared import utils as shared_utils
from shared import sparql as shared_sparql
import json
import pprint
import re
import requests
from markupsafe import Markup

from contextlib import closing
from timeit import default_timer as timer
from urllib.parse import unquote, urlparse

from flask import current_app as app

from application.main import cache, limiter
from application.modules import database as mdb
from application.modules import sparql as sparql
from application.modules import utils as mtu
from application.modules.descriptor_view import parse_adview
from application.modules.auth import login_required, check_pwd, get_auth_version

from flask import (
    abort,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

requests.packages.urllib3.disable_warnings()
pp = pprint.PrettyPrinter(indent=2)


def ref_redirect():
    fallback = url_for("intro")
    referrer = request.referrer

    if not referrer:
        return fallback

    try:
        purl = urlparse(referrer)
        decoded_path = unquote(purl.path or "/")
    except (TypeError, ValueError, UnicodeError):
        return fallback

    # Allow only HTTP(S) URLs.
    if purl.scheme and purl.scheme not in {"http", "https"}:
        return fallback

    # Reject referrers from another host.
    if purl.netloc and purl.netloc.lower() != request.host.lower():
        return fallback

    # Require a local absolute path.
    if not decoded_path.startswith("/"):
        return fallback

    # Reject protocol-relative paths, including encoded variants.
    if decoded_path.startswith("//"):
        return fallback

    # Some clients interpret backslashes as path separators.
    if "\\" in decoded_path:
        return fallback

    # Reject control characters.
    if any(ord(char) < 32 for char in decoded_path):
        return fallback

    # Return the original encoded path to preserve URL semantics.
    new_url = purl.path or "/"

    if purl.query:
        new_url = f"{new_url}?{purl.query}"

    return new_url


def show_elapsed(begin, started=None, tag="", msg=False):

    # To turn OFF return here:
    # return

    # begin = timer()
    process = 0

    elapsed = timer() - begin
    if started:
        process = timer() - started

    app.logger.debug(f"{elapsed:.3f} {process:.3f} {tag}")

    if msg:
        return "%.3f" % elapsed + "s"

    return elapsed


#  Pages


@app.route("/", methods=["GET"])
@login_required
def intro():

    t0 = timer()

    stats_user = []
    stats_user = mdb.getAuditUserStatus(userid=session["userid"], route="intro")

    show_elapsed(t0, tag="stats_user")

    status = []
    events = []
    stats_initial = {}
    stats_actual = {}
    show_stats = False
    worker = app.config["WORKER_HOST"]
    endpoint = shared_utils.getSparqlEndpoint()

    initial = shared_utils.getStatsFpath("initial")
    actual = shared_utils.getStatsFpath("actual")

    show_elapsed(t0, tag="getStatsFpath finished")

    worker_check = checkWorker(worker)
    show_elapsed(t0, tag="worker_check")

    api_check = checkApi(endpoint)
    show_elapsed(t0, tag="api_check")

    if worker_check == "ERROR":
        msg = "Background worker is NOT running/available !"
        flash(msg, "danger")

    elif api_check == "ERROR":
        msg = "SPARQL endpoint is NOT running/available !"
        flash(msg, "warning")

    else:
        if initial.is_file() and actual.is_file():
            show_stats = True
            stats_initial = shared_utils.loadJsonFile(initial)
            stats_actual = shared_utils.loadJsonFile(actual)

            show_elapsed(t0, tag="loadJsonFile")

            if shared_utils.fileOld(actual, app.config["REFRESH_AFTER"]):

                mtu.callWorker(stat="actual")
        else:
            mtu.callWorker(stat="all")

    if session["ugroup"] in ["admin", "manager", "editor"]:
        status = mdb.getAuditStatus()
        events = mdb.getAuditEvent()

        show_elapsed(t0, tag="getAudit")

    show_elapsed(t0, tag="ready to render")

    return render_template(
        "intro.html",
        stats_user=stats_user,
        status=status,
        events=events,
        show_stats=show_stats,
        initial=stats_initial,
        actual=stats_actual,
    )


@app.route("/settings/set_style/", methods=["POST"])
@login_required
def settings():

    if request.form.get("theme"):
        theme = request.form.get("theme").strip()
        if theme in ["slate", "spacelab", "flatly"]:
            session["theme"] = theme
    else:
        session["theme"] = app.config["DEFAULT_THEME"]

    return redirect(ref_redirect())


@app.route("/todo/", defaults={"tlist": "Preferred"}, methods=["GET"])
@app.route("/todo/list:<tlist>", methods=["GET"])
@login_required
def todo(tlist):

    hits = None
    tlist_check = tlist.lower()
    if tlist_check in [
        "preferred",
        "nonpreferred",
        "preftermmissing",
        "scopenote",
        "nonprefscopenote",
        "customconcepts",
        "duplicates",
        "duplicates_eng",
        "mesht_predicates",
    ]:
        session["tlist"] = tlist
        template = "reports/todo_" + tlist
        data = shared_sparql.getSparqlData(template)
        if data:
            # pp.pprint(data)
            hits = sparql.parseSparqlData(data)
            # pp.pprint(hits)

    else:
        session.pop("tlist", None)
        tlist = "Select a list"

    return render_template("todo.html", tlist_check=tlist_check, tlist=tlist, hits=hits)


@app.route("/new/list:<tlist>", methods=["GET"])
@login_required
def new_translations(tlist: str) -> str:
    """List current term and scope-note additions in the configured MeSH year."""
    if tlist.lower() == "preferred":
        query = mdb.getNewlyTranslatedPreferredDuis()
        positions = {(dui, ""): index for index, dui in enumerate(query)}
        template = "reports/new_Preferred"
        list_title = "Preferred concepts: preferred terms"
    elif tlist.lower() == "nonpreferred":
        query = mdb.getNewlyTranslatedNonPreferredConcepts()
        positions = {
            (item["dui"], item["curi"]): index for index, item in enumerate(query)
        }
        template = "reports/new_nonPreferred"
        list_title = "Non-Preferred concepts: preferred terms"
    elif tlist.lower() == "scopenote":
        query = mdb.getNewlyTranslatedScopeNoteConcepts()
        positions = {
            (item["dui"], item["curi"]): index for index, item in enumerate(query)
        }
        template = "reports/new_ScopeNote"
        list_title = "Preferred concepts: scope notes"
    elif tlist.lower() == "nonprefscopenote":
        query = mdb.getNewlyTranslatedScopeNoteConcepts()
        positions = {
            (item["dui"], item["curi"]): index for index, item in enumerate(query)
        }
        template = "reports/new_nonPrefScopeNote"
        list_title = "Non-Preferred concepts: scope notes"
    else:
        abort(404)

    hits = None
    if query:
        data = shared_sparql.getSparqlData(template, query=query)
        if data is None:
            abort(503)
        hits = sparql.parseSparqlData(data)
        if hits:
            hits["results"]["bindings"].sort(
                key=lambda row: positions[
                    (row["d"]["repr"], row.get("c", {}).get("value", ""))
                ]
            )

    return render_template("new_translations.html", hits=hits, list_title=list_title)


@app.route("/update_clipboard/", defaults={"dui": ""}, methods=["POST"])
@app.route("/update_clipboard/dui:<dui>", methods=["POST"])
@login_required
def update_clipboard(dui):

    if request.form.get("action"):

        session.modified = True

        dui = dui.replace("?", "").strip()
        duri = app.config["SOURCE_NS"] + dui
        locked_by = mtu.get_locked_by(session["userid"], session["uname"])
        label = request.form.get("label")

        if request.form["action"] in ("lock", "unlock"):
            if session["ugroup"] not in ("admin", "manager", "editor", "contributor"):
                abort(403)
            if shared_utils.getLockFpath("lockdb").is_file():
                abort(403)
            if not re.fullmatch(r"[DQ][0-9]+", dui):
                abort(400)
            data = shared_sparql.getSparqlData("descriptor", query=dui)
            if not data:
                abort(503)
            if not data["results"]["bindings"]:
                abort(404)
            descriptor = sparql.parseDescriptor(data)
            owner = descriptor.get("lockedBy")
            if (
                owner
                and owner != locked_by
                and session["ugroup"] not in ("admin", "manager")
            ):
                abort(403)

        if request.form["action"] == "clear":
            session.pop("visited", {})
            session.pop("visited_check", [])

            params = mtu.get_uparams_skeleton()
            mdb.updateUserParams(session["userid"], json.dumps(params))

        elif request.form["action"] == "add":

            params = mtu.get_uparams(session["userid"])
            switch = False

            if dui not in params["selected_check"]:
                params["selected"].update({dui: label})
                params["selected_check"].append(dui)
                switch = True

            if len(params["selected_check"]) > app.config["CLIPBOARD_SIZE"]:
                rem = params["selected_check"].pop(0)
                del params["selected"][rem]

            if switch:
                mdb.updateUserParams(session["userid"], json.dumps(params))

        elif request.form["action"] == "append":

            params = mtu.get_uparams(session["userid"])
            dlist = mtu.get_dui_labels(request.form, "append", with_values=False)
            ddict = mtu.get_dui_labels(request.form, "append")
            switch = False

            for dui in dlist:
                if dui not in params["selected_check"]:
                    params["selected"].update({dui: ddict[dui]})
                    params["selected_check"].append(dui)
                    switch = True

                if len(params["selected_check"]) > app.config["CLIPBOARD_SIZE"]:
                    rem = params["selected_check"].pop(0)
                    del params["selected"][rem]
                    switch = True

            if switch:
                mdb.updateUserParams(session["userid"], json.dumps(params))

        elif request.form["action"] == "remove" and session["ugroup"] != "admin":

            dlist = mtu.get_dui_labels(request.form, "remove", with_values=False)

            if dlist:
                params = mtu.get_uparams(session["userid"])
                for dui in dlist:
                    params["selected_check"].remove(dui)
                    del params["selected"][dui]

                mdb.updateUserParams(session["userid"], json.dumps(params))

        elif request.form["action"] == "lock" and dui:
            resp_ok = sparql.updateTriple(
                template="lock",
                uri=duri,
                predicate="lock",
                value=locked_by,
                dui=dui,
                cache=cache,
            )
            if resp_ok:
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    otype="descriptor",
                    opid=dui,
                    dui=dui,
                    label=label,
                    event="lock",
                    tstate="locked",
                )

        elif request.form["action"] == "unlock" and dui:
            resp_ok = sparql.updateTriple(
                template="lock", uri=duri, predicate="unlock", dui=dui, cache=cache
            )
            if resp_ok:
                audit = mdb.getAuditLocked(dui)
                if audit:
                    if audit.get("apid"):
                        mdb.updateAuditResolved(
                            audit["apid"],
                            tstate="unlocked",
                            resolvedby=session["uname"],
                        )

    else:
        flash("Bad request !", "danger")

    return redirect(ref_redirect())


def _require_descriptor_edit(dui: str) -> None:
    """Check maintenance state and descriptor existence without cached data."""
    if shared_utils.getLockFpath("lockdb").is_file():
        abort(403)
    if not re.fullmatch(r"[DQ][0-9]+", dui):
        abort(400)
    data = shared_sparql.getSparqlData("descriptor", query=dui)
    if not data:
        abort(503)
    if not data["results"]["bindings"]:
        abort(404)


def _flash_change(message: str, category: str, propose: str | None) -> None:
    """Show successful proposals with a consistent prefix and alert category."""
    if propose == "true":
        flash("Proposed: " + message, "info")
    else:
        flash(message, category)


@app.route("/update_concept/dui:<dui>/pref:<pref>", methods=["POST"])
@login_required
def update_concept(dui, pref):

    if session["ugroup"] in ["viewer", "disabled", "locked"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    _require_descriptor_edit(dui)
    action = request.form["action"].strip()
    # pp.pprint(request.form)

    if action == "purge" and session["ugroup"] not in ["admin", "manager"]:
        return redirect(url_for("search", dui=dui))

    if action == "delete" and session["ugroup"] not in ["admin", "manager", "editor"]:
        return redirect(url_for("search", dui=dui))

    if (
        request.form.get("concept")
        and request.form.get("label")
        and action in ["insert", "update", "delete", "purge"]
    ):

        dui = dui.replace("?", "").strip()
        pref_concept = app.config["SOURCE_NS"] + pref.replace("?", "").strip()
        concept = request.form["concept"].replace("?", "").strip()
        cui = mtu.getCui(concept)
        label = request.form["label"].replace("?", "").strip()

        if concept == "NEW":
            concept = app.config["TARGET_NS"] + cui

        # cpid = request.form['cpid'].strip()

        form_changed = request.form["form_changed"].strip()
        propose = request.form.get("propose")

        if not propose:
            if action == "purge":
                propose = "false"
            else:
                propose = "true"

        params = {}
        params["cui"] = cui
        params["curi"] = concept
        concept_list = []
        term_list = []
        event = ""

        skip_terms = False

        if action in ["delete", "purge"] and app.config["TARGET_NS"] in concept:
            form_changed = "true"
            event = action + "_concept"

            cd = {}
            cd["concept"] = concept
            cd["operation"] = action
            concept_list.append(cd)
            params["old"] = mtu.getParamsForAudit(dui, concept, cui)

        elif action not in ["delete", "purge"] and form_changed == "true":
            # Source concepts and disabled relationship controls omit concept-rel.
            # These edits still clear the concept's notTranslatable flag.
            cd = {"operation": "clear_notrx"}

            if action == "insert":
                event = "insert_concept"
                params["old"] = {}
            else:
                event = "update_concept"
                params["old"] = mtu.getParamsForAudit(dui, concept, cui)

            if request.form.get("concept-rel"):
                rel = request.form["concept-rel"].strip()
                if rel in ["narrowerConcept", "broaderConcept", "relatedConcept"]:
                    cd["rel"] = rel
                    if action == "insert":
                        cd["operation"] = "insert"
                    else:
                        cd["operation"] = "upsert"

                    if request.form.get("concept-tnote"):
                        cn = request.form["concept-tnote"]
                        cd["cnote"] = mtu.sanitize_input(cn)

            if request.form.get("concept-notrx"):
                event = "set_notrx"
                cd["operation"] = "set_notrx"
                cd["notrx"] = "notrx"
                skip_terms = True
            else:
                cd["notrx"] = "ok"

            if cd:
                cd["dui"] = dui
                cd["pref_concept"] = pref_concept
                cd["concept"] = concept
                concept_list.append(cd)

            if not skip_terms:
                term_list = mtu.getTermList(request.form, concept, dui)

        # pp.pprint(concept_list)
        # pp.pprint(term_list)

        if form_changed == "true":

            # result_ok = False
            result_ok = sparql.updateSparqlBatch(
                "concept",
                concept_list=concept_list,
                term_list=term_list,
                dui=dui,
                cache=cache,
            )

            if result_ok:
                params["new"] = mtu.getParamsForAudit(dui, concept, cui)
                # pp.pprint(params)

                try:
                    detail = mtu.getAuditDetail(event, params)
                except:  # noqa: E722
                    detail = event

                if propose == "true":
                    tstate = "pending"
                elif action == "delete":
                    tstate = "deleted"
                elif action == "purge":
                    tstate = "purged"
                else:
                    tstate = "updated"

                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event=event,
                    tstate=tstate,
                    params=json.dumps(params),
                )

            if result_ok and event == "insert_concept":
                msg = "Concept CREATED : " + label
                _flash_change(msg, "info", propose)

            elif result_ok and event == "update_concept":
                msg = "Concept UPDATED : " + label
                _flash_change(msg, "success", propose)

            elif result_ok and event == "set_notrx":
                msg = "Concept set as NOT Translatable : " + label
                _flash_change(msg, "warning", propose)

            elif result_ok and event == "delete_concept":
                msg = "Concept DELETED : " + label
                _flash_change(msg, "secondary", propose)

            elif result_ok and event == "purge_concept":
                msg = "Concept PURGED : " + label
                _flash_change(msg, "primary", propose)

            else:
                msg = "Operation FAILED for Concept : " + concept
                flash(msg, "danger")
                app.logger.error(f"[update_concept] {msg}")

    return redirect(url_for("search", dui=dui))


@app.route("/add_cpid/dui:<dui>/cui:<cui>", methods=["POST"])
@login_required
def add_cpid(dui, cui):

    if shared_utils.getLockFpath("lockdb").is_file():
        abort(403)

    if session["ugroup"] not in ["admin"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    if len(cui) != 36 or not dui.startswith("D"):
        msg = "Action NOT applicable"
        flash(msg, "danger")
        return redirect(url_for("search"))

    with mtu.concept_identifier_lock():
        return _allocate_cpid(dui, cui)


def _allocate_cpid(dui: str, cui: str):
    """Allocate an identifier while the caller holds the allocation lock."""
    fpath = app.config["pid_counter_file"]
    pid_counter = shared_utils.loadJsonFile(fpath, default={})
    cnt = pid_counter.get("cpid_count", 0) + 1
    issued = pid_counter.get("issued", [])
    issued_for = pid_counter.get("issued_for", [])

    prefix = app.config["PID_PREFIX_CONCEPT"] + app.config["TARGET_YEAR"]
    cpid = prefix + str(cnt).zfill(4)

    if cpid not in issued and cui not in issued_for:
        issued.append(cpid)
        issued_for.append(cui)
        pid_counter["cpid_count"] = cnt
        pid_counter["issued"] = issued
        pid_counter["issued_for"] = issued_for
        curi = app.config["TARGET_NS"] + cui

        check = True
        updated = False
        cpid_result = shared_sparql.getSparqlData("get_cpid", query=cpid, concept=curi)

        if cpid_result:
            if cpid_result.get("results"):
                if cpid_result["results"]["bindings"]:
                    check = False
                    msg = "CUI already exist !"
                    flash(msg, "danger")
                    app.logger.error(f"[add_cpid] {msg} : {cpid} for {curi}")
                    return redirect(ref_redirect())
        if check:
            updated = sparql.updateTriple(
                template="set_cpid",
                insert=True,
                uri=curi,
                predicate="mesht:identifier",
                value=cpid,
                lang=None,
                dui=dui,
                cache=cache,
            )

        if updated:
            shared_utils.writeJsonFile(fpath, pid_counter)
            mdb.addAudit(
                session["uname"],
                userid=session["userid"],
                otype="concept",
                detail=dui,
                label=cpid,
                opid=cui,
                dui=dui,
                event="create_pid",
                tstate="updated",
            )
            msg = "CUI generated: " + cpid
            flash(msg, "info")
            app.logger.info(f"[add_cpid] {msg} : {cpid} for {curi}")
        else:
            msg = "CUI update FAILED !"
            flash(msg, "danger")
            app.logger.error(f"[add_cpid] {msg} : {cpid} for {curi}")

    else:
        msg = "CUI already issued - please try again"
        flash(msg, "warning")

    return redirect(ref_redirect())


@app.route("/update_note/dui:<dui>", methods=["POST"])
@login_required
def update_note(dui):

    if session["ugroup"] in ["viewer", "disabled", "locked"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        app.logger.warning(f"[update_note] {dui} : {msg}")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    _require_descriptor_edit(dui)
    if request.form.get("predicate") and request.form.get("label"):
        dui = dui.replace("?", "").strip()
        predicate = request.form["predicate"].replace("?", "").strip()
        label = request.form["label"].replace("?", "").strip()

        if predicate not in app.config["DESC_NOTES"]:
            msg = "Unknown mesht: predicate"
            flash(msg, "danger")
            app.logger.error(f"[update_note] {msg}")
            return (
                render_template("errors/error_page.html", errcode=403, error=msg),
                403,
            )

        duri = app.config["SOURCE_NS"] + dui

        if request.form["tnote_changed"] == "true":
            tnote = mtu.sanitize_input(request.form["tnote"])
            tnoteo = mtu.sanitize_input(request.form["tnote_original"], normalize=False)

            insert = True
            if tnote == "":
                insert = False

            resp_ok = False
            resp_ok = sparql.updateTriple(
                template="note",
                insert=insert,
                uri=duri,
                predicate=predicate,
                value=tnote,
                dui=dui,
                cache=cache,
            )
            params = {}
            params["dui"] = dui
            params["duri"] = duri
            params["predicate"] = predicate

            if resp_ok and insert is True:
                params["new"] = tnote

                if not tnoteo:
                    event = "insert_note"
                    detail = predicate + " NEW"
                    params["old"] = mtu.sanitize_input(request.form["note_def"])
                else:
                    event = "update_note"
                    detail = predicate
                    params["old"] = tnoteo

                msg = predicate + " UPDATED : " + dui
                flash(msg, "success")
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    otype="descriptor",
                    opid=dui,
                    dui=dui,
                    label=label,
                    detail=detail,
                    event=event,
                    params=json.dumps(params),
                )
            elif resp_ok:
                detail = predicate + " DELETE"
                params["old"] = tnoteo
                params["new"] = ""

                msg = predicate + " DELETED : " + dui
                flash(msg, "secondary")
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    otype="descriptor",
                    opid=dui,
                    dui=dui,
                    label=label,
                    detail=detail,
                    event="delete_note",
                    tstate="deleted",
                    params=json.dumps(params),
                )
            else:
                msg = "Update note FAILED for : " + dui + " - " + predicate
                flash(msg, "warning")
                app.logger.warning(msg)

    return redirect(url_for("search", dui=dui, tab="notes"))


@app.route("/update_scopenote/dui:<dui>", methods=["POST"])
@login_required
def update_scopenote(dui):

    if session["ugroup"] in ["viewer", "disabled", "locked"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    _require_descriptor_edit(dui)
    if request.form.get("concept") and request.form.get("label"):
        dui = dui.replace("?", "").strip()
        concept = request.form["concept"].replace("?", "").strip()
        cui = mtu.getCui(concept)
        label = request.form["label"].replace("?", "").strip()
        propose = request.form.get("propose")

        if propose == "true":
            tstate = "pending"
        else:
            tstate = "updated"

        source_note = mtu.sanitize_input(request.form.get("source_note", ""))
        source_old = mtu.sanitize_input(
            request.form.get("source_note_original", ""), normalize=False
        )
        if (
            request.form.get("source_note_changed") == "true"
            and source_note != source_old
        ):
            source_lang = app.config["TARGET_LANG"]
            source_ok = sparql.updateTriple(
                template="note",
                insert=bool(source_note),
                uri=concept,
                predicate="sourceNote",
                value=source_note,
                lang=source_lang,
                dui=dui,
                cache=cache,
            )
            if source_ok:
                operation = (
                    "delete"
                    if not source_note
                    else "update" if source_old else "insert"
                )
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail="sourceNote",
                    opid=cui,
                    dui=dui,
                    event=operation + "_sourceNote",
                    tstate=(
                        "deleted" if not source_note and propose != "true" else tstate
                    ),
                    params=json.dumps(
                        {
                            "cui": cui,
                            "curi": concept,
                            "predicate": "sourceNote",
                            "lang": source_lang,
                            "old": source_old,
                            "new": source_note,
                        }
                    ),
                )
                _flash_change(
                    "Source note UPDATED" if source_note else "Source note DELETED",
                    "success" if source_note else "secondary",
                    propose,
                )
            else:
                flash("Update sourceNote FAILED for : " + concept, "warning")
                app.logger.warning("Update sourceNote FAILED for : %s", concept)

        predicate = "scopeNote"

        if (
            request.form["scnt_changed"] == "true"
            or request.form.get("scnt_update_force") == "on"
        ):
            scnt = mtu.sanitize_input(request.form["scnt"])
            scnto = mtu.sanitize_input(request.form["scnt_original"], normalize=False)

            insert = True
            if scnt == "":
                insert = False

            resp_ok = False
            resp_ok = sparql.updateTriple(
                template="note",
                insert=insert,
                uri=concept,
                predicate=predicate,
                value=scnt,
                dui=dui,
                cache=cache,
            )
            params = {}
            params["cui"] = cui
            params["curi"] = concept
            params["predicate"] = predicate

            if resp_ok and insert is True:
                params["new"] = scnt

                if not scnto:
                    detail = "scopeNoteTrx NEW"
                    event = "insert_scopeNoteTrx"
                    params["old"] = mtu.sanitize_input(request.form["scn_def"])
                else:
                    detail = "scopeNoteTrx"
                    event = "update_scopeNoteTrx"
                    params["old"] = scnto

                msg = "ScopeNoteTrx UPDATED"
                _flash_change(msg, "success", propose)
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event=event,
                    tstate=tstate,
                    params=json.dumps(params),
                )

            elif resp_ok:
                detail = "scopeNoteTrx DELETE"
                params["old"] = scnto
                params["new"] = ""

                if propose != "true":
                    tstate = "deleted"

                msg = "ScopeNoteTrx DELETED"
                _flash_change(msg, "secondary", propose)
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event="delete_scopeNoteTrx",
                    tstate=tstate,
                    params=json.dumps(params),
                )

            else:
                msg = "Update ScopeNoteTrx FAILED for : " + concept
                flash(msg, "warning")
                app.logger.warning(msg)

            # pp.pprint(params)

        if request.form["scne_changed"] == "true":
            scne = mtu.sanitize_input(request.form["scne"])
            scneo = mtu.sanitize_input(request.form["scne_original"], normalize=False)

            insert = True
            if scne == "":
                insert = False

            resp_ok = False
            resp_ok = sparql.updateTriple(
                template="note",
                insert=insert,
                predicate=predicate,
                uri=concept,
                value=scne,
                lang="en",
                dui=dui,
                cache=cache,
            )
            params = {}
            params["cui"] = cui
            params["curi"] = concept
            params["lang"] = "en"
            params["predicate"] = predicate

            if resp_ok and insert is True:
                params["old"] = scneo
                params["new"] = scne

                if not scneo:
                    detail = "scopeNote NEW"
                    event = "insert_scopeNote"
                else:
                    detail = "scopeNote"
                    event = "update_scopeNote"

                msg = "English ScopeNote UPDATED"
                _flash_change(msg, "success", propose)
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event=event,
                    tstate=tstate,
                    params=json.dumps(params),
                )

            elif resp_ok:
                detail = "scopeNote DELETE"
                params["old"] = scneo
                params["new"] = ""

                if propose != "true":
                    tstate = "deleted"

                msg = "English ScopeNote DELETED"
                _flash_change(msg, "secondary", propose)
                mdb.addAudit(
                    session["uname"],
                    userid=session["userid"],
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event="delete_scopeNote",
                    tstate=tstate,
                    params=json.dumps(params),
                )

            else:
                msg = "Update EngScopeNote FAILED : " + concept
                flash(msg, "warning")
                app.logger.warning(msg)

            # pp.pprint(params)

    return redirect(url_for("search", dui=dui))


@app.route("/update_audit/", methods=["POST"])
@login_required
def update_audit():

    if session["ugroup"] not in ["admin", "manager", "editor"]:
        abort(403)

    if shared_utils.getLockFpath("lockdb").is_file():
        abort(403)

    if (
        request.form.get("dui")
        and request.form.get("apid")
        and request.form.get("approved")
    ):
        dui = request.form["dui"].replace("?", "").strip()
        apid = request.form["apid"].replace("?", "").strip()
        appr = request.form["approved"].strip()
        event = request.form["event"].strip()
        cui = request.form.get("cui", "").strip()
        note = request.form.get("anote", "").strip()
        backlink = request.form.get("backlink", "").strip()

        audit = mdb.getAuditRecord(apid)

        if not audit:
            msg = "Update FAILED : No Audit record found for : " + apid
            flash(msg, "danger")
            app.logger.error(msg)
            return redirect(url_for("search", dui=dui))

        event = audit["event"]
        if audit.get("resolvedby"):
            msg = "Update CANCELLED : Audit already updated for : " + event
            flash(msg, "warning")
            return redirect(url_for("search", dui=dui))

        if appr == "true":
            tstate = "approved"
        else:
            tstate = "rejected"

        rollback_message = None
        result_ok = True
        if tstate == "rejected" and audit.get("event") == "set_notrx":
            params = json.loads(audit["params"])
            curi = params.get("curi")
            old = params.get("old", {})
            if not curi or "terms" not in old:
                flash(
                    "Rollback FAILED: The previous concept terms are missing.", "danger"
                )
                return redirect(url_for("search", dui=dui, tab="history"))
            term_list = [
                dict(
                    term,
                    operation="restore",
                    concept=curi,
                    turi=term["rt"],
                    rel="preferredTerm" if term["ttype"] == "B" else "term",
                )
                for term in old["terms"]
            ]
            result_ok = sparql.updateSparqlBatch(
                "concept",
                concept_list=[dict(operation="clear_notrx", concept=curi, notrx="ok")],
                term_list=term_list,
                dui=audit["dui"],
                cache=cache,
            )
            rollback_message = "Concept terms RESTORED and concept SET as Translatable"

        elif tstate == "rejected" and event in (
            "delete_concept",
            "insert_concept",
            "delete_scopeNote",
            "delete_scopeNoteTrx",
            "insert_sourceNote",
            "update_sourceNote",
            "delete_sourceNote",
        ):
            params = json.loads(audit.get("params") or "{}")
            curi = params.get("curi")
            if not curi:
                flash("Rollback FAILED: The concept snapshot is missing.", "danger")
                return redirect(url_for("search", dui=dui, tab="history"))
            if event in ("delete_concept", "insert_concept"):
                operation = "restore" if event == "delete_concept" else "delete"
                result_ok = sparql.updateSparqlBatch(
                    "concept",
                    concept_list=[dict(concept=curi, operation=operation)],
                    term_list=[],
                    dui=audit["dui"],
                    cache=cache,
                )
                rollback_message = (
                    "Concept RESTORED : " + cui
                    if event == "delete_concept"
                    else "Concept proposal REJECTED : " + cui
                )
            else:
                predicate = params.get("predicate")
                old = params.get("old")
                if not predicate or not isinstance(old, str):
                    flash("Rollback FAILED: The previous note is missing.", "danger")
                    return redirect(url_for("search", dui=dui, tab="history"))
                result_ok = sparql.updateTriple(
                    template="note",
                    insert=bool(old),
                    uri=curi,
                    predicate=predicate,
                    value=old,
                    lang=params.get("lang") or app.config["TARGET_LANG"],
                    dui=audit["dui"],
                    cache=cache,
                )
                rollback_message = "Concept note changes REVERTED : " + cui

        if not result_ok:
            flash(
                "Rollback FAILED: The proposal remains pending. Try again later.",
                "danger",
            )
            return redirect(url_for("search", dui=dui, tab="history"))

        upd_err = None
        upd_err = mdb.updateAuditResolved(
            apid, tstate=tstate, resolvedby=session["uname"], note=note
        )

        if upd_err:
            msg = (
                "Audit FAILED for : "
                + event
                + " | cui: "
                + cui
                + " | tstate: "
                + tstate
            )
            flash(msg, "danger")
            app.logger.error(msg)
            return redirect(url_for("search", dui=dui))

        if rollback_message:
            flash(rollback_message, "success")
            return redirect(url_for("search", dui=dui))

        if tstate == "rejected":
            msg = event.upper() + " marked as REJECTED - revert the changes manually !"
            flash(msg, "warning")
            return redirect(url_for("search", dui=dui, tab="history", apid=apid))

        if backlink == "ref":
            return redirect(ref_redirect())
        else:
            return redirect(url_for("search", dui=dui, tab="history"))


@app.route("/compare/", defaults={"dui": ""}, methods=["GET"])
@app.route("/compare/dui:<dui>", methods=["GET"])
@login_required
def compare(dui):

    dview = ""
    prev = ""
    dif = ""

    if request.args.get("year"):
        year = request.args.get("year")
        year = mtu.sanitize_input(year, normalize=False)
    else:
        year = app.config["PREV_YEAR_DEF"]

    if year not in app.config["PREV_YEARS"]:
        year = app.config["PREV_YEAR_DEF"]

    if not dui:
        dui = session.get("dui", "")

    if dui:
        dui = dui.replace("?", "").strip()
        otype = getObjType(dui)
        dview_data = shared_sparql.getSparqlData(
            "descriptor_view",
            query=dui,
            output="tsv",
            key=dui + "_diff",
            cache=cache,
            otype=otype,
        )
        if dview_data:
            dview = mtu.cleanDescView(dview_data)

        prev_data = sparql.getSparqlDataExt(
            dui, "tsv", year=year, key=dui + "_prev_" + year, cache=cache, otype=otype
        )
        if prev_data:
            prev = mtu.cleanDescView(prev_data)

        if dview and prev:
            dif = mtu.getDiff(prev, dview)

    return render_template(
        "compare.html", dui=dui, year=year, dview=dview, prev=prev, dif=dif
    )


@app.route("/audit/", defaults={"dui": "", "cui": ""}, methods=["GET"])
@app.route("/audit/dui:<dui>", defaults={"cui": ""}, methods=["GET"])
@app.route("/audit/dui:<dui>/cui:<cui>", methods=["GET"])
@login_required
def audit(dui, cui):

    if dui:
        dui = dui.replace("?", "").strip()
        session["adui"] = dui
    else:
        session.pop("adui", None)

    audit = {}
    target_years = mdb.getTargetYears()

    year = None
    if request.args.get("year"):
        yr = int(request.args.get("year"))
        if yr in target_years:
            year = yr

    if dui:
        if cui:
            cui = cui.replace("?", "").strip()
        dui = dui.replace("?", "").strip()
        audit = mdb.getAuditForItem(dui, cui=cui, targetyear=year)
        mtu.getAuditDict(audit)
        # pp.pprint(audit)

    return render_template(
        "audit.html",
        dui=dui,
        cui=cui,
        audit=audit,
        target_years=target_years,
        year=year,
    )


@app.route(
    "/approve/",
    defaults={"userid": "", "username": "", "status": "", "event": ""},
    methods=["GET"],
)
@app.route(
    "/approve/status:<status>",
    defaults={"userid": "", "username": "", "event": ""},
    methods=["GET"],
)
@app.route(
    "/approve/event:<event>",
    defaults={"userid": "", "username": "", "status": ""},
    methods=["GET"],
)
@app.route(
    "/approve/event:<event>/userid:<userid>/user:<username>",
    defaults={"status": ""},
    methods=["GET"],
)
@app.route(
    "/approve/status:<status>/event:<event>",
    defaults={"userid": "", "username": ""},
    methods=["GET"],
)
@app.route(
    "/approve/status:<status>/event:<event>/userid:<userid>",
    defaults={"username": ""},
    methods=["GET"],
)
@app.route(
    "/approve/userid:<userid>",
    defaults={"username": "", "status": "", "event": ""},
    methods=["GET"],
)
@app.route(
    "/approve/userid:<userid>/user:<username>",
    defaults={"status": "", "event": ""},
    methods=["GET"],
)
@app.route(
    "/approve/userid:<userid>/user:<username>/status:<status>",
    defaults={"event": ""},
    methods=["GET"],
)
@app.route(
    "/approve/userid:<userid>/user:<username>/status:<status>/event:<event>",
    methods=["GET"],
)
@login_required
def approve(status, event, userid, username):

    if session["ugroup"] not in ["admin", "manager", "editor", "contributor"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    if userid:
        session["auserid"] = userid
    else:
        session.pop("auserid", None)

    if username:
        session["ausername"] = username
    else:
        session.pop("ausername", None)

    if session["ugroup"] not in ["admin", "manager", "editor"]:
        userid = session["userid"]
        username = session["uname"]

    if status not in [
        "pending",
        "approved",
        "rejected",
        "deleted",
        "purged",
        "updated",
        "locked",
        "unlocked",
    ]:
        status = "pending"

    statuses = []
    users = []

    year = None
    if request.args.get("year"):
        target_years = mdb.getTargetYears()
        yr = int(request.args.get("year"))
        if yr in target_years:
            year = yr

    if event:
        if session["ugroup"] not in ["admin", "manager", "editor"]:
            statuses = mdb.getAuditUserStatus(userid=userid, targetyear=year)
        else:
            statuses = mdb.getAuditEventStatus(event, targetyear=year)
        users = mdb.getAuditUsersEvent(
            event, userid=userid, tstate=status, targetyear=year, route="approve"
        )
    else:
        statuses = mdb.getAuditUserStatus(userid=userid, targetyear=year)
        users = mdb.getAuditUserStatus(
            userid=userid, tstate=status, targetyear=year, route="approve"
        )

    pending = {}
    if userid:
        pending = mdb.getAuditPending(userid=userid, event=event)
        mtu.getAuditDict(pending)

    resolved = {}
    if userid and status != "pending":
        resolved = mdb.getAuditResolved(
            userid, tstate=status, event=event, targetyear=year
        )
    elif userid:
        resolved = mdb.getAuditResolved(userid, event=event, targetyear=year)

    mtu.getAuditDict(resolved)

    return render_template(
        "approve.html",
        statuses=statuses,
        users=users,
        status=status,
        event=event,
        userid=userid,
        username=username,
        pending=pending,
        resolved=resolved,
        year=year,
    )


@app.route("/browse/", defaults={"top": "", "tn": "", "action": ""}, methods=["GET"])
@app.route("/browse/do:<action>", defaults={"top": "", "tn": ""}, methods=["GET"])
@app.route("/browse/<top>", defaults={"tn": "", "action": ""}, methods=["GET"])
@app.route("/browse/<top>/tree:<tn>", defaults={"action": ""}, methods=["GET"])
@app.route("/browse/<top>/do:<action>", defaults={"tn": ""}, methods=["GET"])
@app.route("/browse/<top>/tree:<tn>/do:<action>", methods=["GET"])
@login_required
def browse(top, tn, action):

    hits_cnt = 0
    tree_query = None
    data = None
    tree = {}

    if action == "clear":
        session["show"] = "all"
        session["status"] = "all"

    if not top:
        session.pop("top", None)
        session.pop("tn", None)

    else:
        if not app.config["MESH_TREE"].get(top):
            msg = "Browse: Unknown top treeNumber"
            flash(msg, "warning")
            return (
                render_template("errors/error_page.html", errcode=404, error=msg),
                404,
            )

        session["top"] = top
        session["tn"] = tn

        if request.args.get("show"):
            show = request.args.get("show").strip()
            if show in ["all", "translated", "todo", "scn", "ntx", "notpref"]:
                session["show"] = show

        if request.args.get("status"):
            status = request.args.get("status").strip()
            if status in ["all", "active", "revised", "deleted", "new", "notpref"]:
                session["status"] = status

        tree_query = mtu.getTreeQuery(top, tn=tn)

        if tree_query:
            data = shared_sparql.getSparqlData(
                "tree-browse",
                query=tree_query,
                top=top,
                tn=tn,
                show=session.get("show"),
                status=session.get("status"),
            )
            # pp.pprint(data)
        else:
            msg = "Browse: Bad input parameters"
            flash(msg, "danger")
            app.logger.error(msg)
            return (
                render_template("errors/error_page.html", errcode=500, error=msg),
                500,
            )

        if data:
            tree = sparql.parseSparqlData(data, sort_tree=True)
            # pp.pprint(tree)
            if tree:
                hits_cnt = tree["metadata"]["hits_cnt"]
        else:
            msg = "No response received from backend"
            flash(msg, "danger")
            app.logger.error(msg)
            return (
                render_template("errors/error_page.html", errcode=500, error=msg),
                500,
            )

    if tn:
        subtitle = tn
    elif top:
        subtitle = top
    else:
        subtitle = ""

    return render_template(
        "browse.html",
        hits_cnt=hits_cnt,
        top=top,
        tn=tn,
        subtitle=subtitle,
        tree=tree,
        show=session.get("show"),
        status=session.get("status"),
    )


@app.route("/search/", defaults={"dui": "", "action": ""}, methods=["GET"])
@app.route("/search/dui:<dui>", defaults={"action": ""}, methods=["GET"])
@app.route("/search/do:<action>", defaults={"dui": ""}, methods=["GET"])
@login_required
def search(dui, action):

    t0 = timer()

    text_query = None
    hits_key = "hits_" + str(session["userid"])
    tab = "concepts"

    if request.args.get("q"):
        tq = request.args.get("q")
        text_query = mtu.sanitize_text_query(tq)
        session["q"] = text_query

    if request.args.get("show"):
        show = request.args.get("show").strip()
        if show in ["all", "translated", "todo", "scn", "ntx", "notpref"]:
            session["sshow"] = show

    if request.args.get("status"):
        status = request.args.get("status").strip()
        if status in ["all", "active", "revised", "deleted", "new", "notpref"]:
            session["sstatus"] = status

    if request.args.get("lang"):
        slang = request.args.get("lang").strip()
        if slang in ["all", "source", "target"]:
            session["slang"] = slang

    if request.args.get("scr"):
        scr = request.args.get("scr").strip()
        if scr in ["yes", "no"]:
            session["scr"] = scr

    if request.args.get("qtp"):
        qtp = request.args.get("qtp").strip()
        if qtp in ["def", "all", "notes"]:
            session["qtp"] = qtp

    if action == "clear":
        session.pop("q", None)
        session.pop("sshow", None)
        session.pop("sstatus", None)
        session.pop("slang", None)
        session.pop("scr", None)
        session.pop("qtp", None)
        session.pop("dui", None)
        session.pop("adui", None)

        text_query = None
        cache.delete(hits_key)

    audit = {}
    descriptor = []
    concepts = {}
    tree = {}
    hits = {}
    hits_cnt = 0
    dview = ""
    adview = None

    if request.args.get("tab"):
        ttab = request.args.get("tab").strip()
        if ttab in [
            "concepts",
            "notes",
            "details",
            "relations",
            "qualifiers",
            "history",
        ]:
            tab = ttab

    if dui:
        dui = dui.replace("?", "").strip()

        started = timer()
        desc_data = shared_sparql.getSparqlData(
            "descriptor", query=dui, key=dui + "_desc", cache=cache
        )
        show_elapsed(t0, started=started, tag="desc_data")

        desc_started = started

        if not desc_data:
            msg = "No response received from backend"
            flash(msg, "danger")
            app.logger.error(msg)
            return (
                render_template("errors/error_page.html", errcode=500, error=msg),
                500,
            )

        descriptor = sparql.parseDescriptor(desc_data)

        if descriptor.get("labels"):
            session["dui"] = dui

            started = timer()
            concepts_data = shared_sparql.getSparqlData(
                "concepts_terms", query=dui, key=dui + "_conc", cache=cache
            )
            show_elapsed(t0, started=started, tag="concepts_data")

            concepts = sparql.parseConcept(concepts_data)

            started = timer()
            tree_data = shared_sparql.getSparqlData(
                "tree", query=dui, key=dui + "_tree", cache=cache
            )
            show_elapsed(t0, started=started, tag="tree_data")

            tree = sparql.parseSparqlData(tree_data)

            started = timer()
            otype = getObjType(dui)
            dview = shared_sparql.getSparqlData(
                "descriptor_view_trx",
                query=dui,
                output="tsv",
                key=dui + "_dview",
                cache=cache,
                otype=otype,
            )
            show_elapsed(t0, started=started, tag="dview_data")

            dview = mtu.cleanDescView(dview)

            adview_data = shared_sparql.getSparqlData("descriptor_view_ag", query=dui)
            if adview_data:
                adview = parse_adview(adview_data)

            store_visited(dui, descriptor["labels"]["en"])
            show_elapsed(t0, started=desc_started, tag="desc_data processed")

            audit = mtu.getAuditDict(mdb.getAuditForItem(dui))

        else:
            msg = "Item not found : " + str(dui)
            flash(msg, "warning")
            app.logger.warning(msg)
            return (
                render_template("errors/error_page.html", errcode=404, error=msg),
                404,
            )

    if text_query:
        data = shared_sparql.getSparqlData(
            "search",
            # "search_old",
            query=text_query,
            show=session.get("sshow"),
            status=session.get("sstatus"),
            slang=session.get("slang"),
            scr=session.get("scr"),
            qtp=session.get("qtp"),
        )
        if data:
            # app.logger.debug(json.dumps(data))
            started = timer()
            hits = sparql.parseSparqlData(data)
            # pp.pprint(hits)
            if hits:
                hits_cnt = hits["metadata"]["hits_cnt"]
                cache.set(hits_key, hits)
            else:
                msg = "Nothing found"
                flash(msg, "warning")

        else:
            msg = "SEARCH : No response received from backend"
            flash(msg, "danger")
            app.logger.error(msg)
            return (
                render_template("errors/error_page.html", errcode=500, error=msg),
                500,
            )

    else:
        cached_hits = cache.get(hits_key)
        if cached_hits:
            hits_cnt = cached_hits["metadata"]["hits_cnt"]
            hits = cached_hits

    show_elapsed(t0, started=t0, tag="before_render")

    return render_template(
        "search.html",
        hits_cnt=hits_cnt,
        hits=hits,
        dui=dui,
        tree=tree,
        descriptor=descriptor,
        concepts=concepts,
        tab=tab,
        show=session.get("sshow"),
        status=session.get("sstatus"),
        slang=session.get("slang"),
        scr=session.get("scr"),
        qtp=session.get("qtp"),
        audit=audit,
        dview=dview,
        adview=adview,
        translation_prompt=(
            # Preserve plain text here. The page embeds this result with tojson.
            render_template(
                "prompt_trx.html", adview=Markup(adview), descriptor=descriptor
            )
            if adview
            else None
        ),
    )


def store_visited(dui, label):
    dui = dui.replace("?", "").strip()

    if not session.get("visited"):
        session["visited"] = {}
        session["visited"].update({dui: label})

        session["visited_check"] = []
        session["visited_check"].append(dui)

    else:
        if dui not in session["visited_check"]:
            session["visited"].update({dui: label})
            session["visited_check"].append(dui)

            if len(session["visited_check"]) > app.config["CLIPBOARD_SIZE"]:
                rem = session["visited_check"].pop(0)
                del session["visited"][rem]


@app.route("/report/", defaults={"userid": "", "year": ""}, methods=["GET"])
@app.route("/report/userid:<userid>", defaults={"year": ""}, methods=["GET"])
@app.route("/report/year:<year>", defaults={"userid": ""}, methods=["GET"])
@app.route("/report/userid:<userid>/year:<year>", methods=["GET"])
@login_required
def report(userid, year):

    if session["ugroup"] not in ["admin", "manager", "editor", "contributor"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    target_years = mdb.getTargetYears()

    if not year:
        if request.args.get("year"):
            year = request.args.get("year")
        else:
            year = app.config["TARGET_YEAR"]

    if int(year) not in target_years:
        year = app.config["TARGET_YEAR"]

    months = mdb.getReportMonth(targetyear=year)
    month = None
    if request.args.get("month"):
        mon = request.args.get("month")
        if mon in months:
            month = mon

    report = {}
    resolved = {}

    if session["ugroup"] not in ["admin", "manager"]:
        userid = session["userid"]
        users = mdb.getUsers(userid=userid)
    else:
        users = mdb.getUsers()

    if request.args.get("report"):
        xrep = request.args.get("report").split("--")

        if len(xrep) != 2:
            abort(403)

        fmt, rep = xrep

        if fmt not in ["csv", "tsv"]:
            abort(403)

        suf = None
        head = None

        if rep == "events":
            suf = "created"
            head = "Month,Username,Event,Status,Count,TargetYear: " + str(year)
        elif rep == "resolved":
            suf = "resolved"
            head = "Month,ResolvedBy,Event,Status,Count,TargetYear: " + str(year)
        else:
            abort(403)

        if suf and head:
            report = mdb.getReport(suf, targetyear=year, userid=userid, mon=month)

            if fmt == "csv":
                resp = make_response(
                    render_template("report-csv.txt", head=head, report=report)
                )
                resp.headers["Content-type"] = "text/csv"
            elif fmt == "tsv":
                head_list = head.split(",")
                head = ("\t").join(head_list)
                resp = make_response(
                    render_template(
                        "report-tsv.txt", head=head, report=report, tab="\t"
                    )
                )
                resp.headers["Content-type"] = "text/tab-separated-values"

            resp.headers["Content-Disposition"] = (
                "attachment; filename=mtw-report-" + rep + "." + fmt
            )
            return resp
        else:
            abort(400)

    else:
        events = mdb.getReport("created", targetyear=year, userid=userid, mon=month)
        resolved = mdb.getReport("resolved", targetyear=year, userid=userid, mon=month)

        return render_template(
            "report.html",
            users=users,
            target_years=target_years,
            year=year,
            userid=userid,
            months=months,
            month=month,
            report=events,
            resolved=resolved,
        )


@app.route("/manage/", defaults={"action": ""}, methods=["GET"])
@app.route("/manage/action:<action>", methods=["POST"])
@login_required
def manage(action):

    if session["ugroup"] not in ["admin", "manager"]:
        msg = "Admin or Manager login required"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    if action == "update_msg" and request.method == "POST":
        msg_head = request.form["hmsg"]
        msg_text = request.form["amsg"]
        msg_show = request.form["action"]

        if msg_show not in ["hide", "show"]:
            msg_show = "hide"

        lockdb = None
        if msg_show == "show":
            lockdb = request.form.get("lockdb")

        lpath = shared_utils.getLockFpath("lockdb")
        if lockdb:
            shared_utils.writeTempLock(lpath, "lockdb")
        else:
            shared_utils.delTempLock(lpath)

        msg = {}
        msg["show"] = msg_show
        msg["text"] = msg_text
        msg["head"] = msg_head

        mpath = shared_utils.getTempFpath("admin-msg", year=False)
        shared_utils.writeJsonFile(mpath, msg)

        return redirect(ref_redirect())

    users = mdb.getUsers()

    exports = {}
    exp_files = {}

    # YYYY_training_base.csv.gz
    exports["training_base_csv"] = shared_utils.getStatsFpath(
        "training_base", ext="csv.gz"
    )

    # YYYY_training_notes.csv.gz
    exports["training_notes_csv"] = shared_utils.getStatsFpath(
        "training_notes", ext="csv.gz"
    )

    # YYYY_umls.tsv.gz
    exports["umls_tsv"] = shared_utils.getStatsFpath("umls", ext="tsv.gz")

    # YYYY_umls_all.tsv.gz
    exports["umls_all_tsv"] = shared_utils.getStatsFpath("umls_all", ext="tsv.gz")

    # YYYY_umls_raw.tsv.gz
    exports["umls_raw_tsv"] = shared_utils.getStatsFpath("umls_raw", ext="tsv.gz")

    # YYYY_lookups.json.gz
    exports["lookups"] = shared_utils.getStatsFpath("lookups", ext="json.gz")

    # YYYY_lookups_rest.json.gz
    exports["lookups_rest"] = shared_utils.getStatsFpath("lookups_rest", ext="json.gz")

    # YYYY_js_all.json.gz
    exports["js_all"] = shared_utils.getStatsFpath("js_all", ext="json.gz")

    # YYYY_js_parsers.json.gz
    exports["js_parsers"] = shared_utils.getStatsFpath("js_parsers", ext="json.gz")

    # YYYY_js_elastic.json.gz
    exports["js_elastic"] = shared_utils.getStatsFpath("js_elastic", ext="json.gz")

    # YYYY_xml_desc.xml
    exports["xml_desc"] = shared_utils.getStatsFpath("xml_desc", ext="xml")

    # YYYY_xml_qualif.xml
    exports["xml_qualif"] = shared_utils.getStatsFpath("xml_qualif", ext="xml")

    # YYYY_marc_mrk.def.txt.gz
    exports["marc_mrk_def"] = shared_utils.getStatsFpath("marc_mrk", ext="def.txt.gz")

    # YYYY_marc_mrk.daw.txt.gz
    exports["marc_mrk_daw"] = shared_utils.getStatsFpath("marc_mrk", ext="daw.txt.gz")

    # YYYY_marc_line.def.txt.gz
    exports["marc_line_def"] = shared_utils.getStatsFpath("marc_line", ext="def.txt.gz")

    # YYYY_marc_line.daw.txt.gz
    exports["marc_line_daw"] = shared_utils.getStatsFpath("marc_line", ext="daw.txt.gz")

    for f in exports:
        fp = exports[f]
        if fp.is_file():
            exp_files[f] = {}
            exp_files[f]["fname"] = fp.name
            exp_files[f]["fdate"] = mtu.getFpathDate(fp)

    # YYYY_umls.tsv
    show_umls_exports = False
    umls_tsv = shared_utils.getTempFpath("umls", ext="tsv")
    if umls_tsv.is_file():
        show_umls_exports = True

    show_lookups_exports = False
    lookups_base = shared_utils.getTempFpath("lookups")
    if lookups_base.is_file():
        show_lookups_exports = True

    show_marc_exports = False
    lookups_rest = shared_utils.getTempFpath("lookups_rest")
    if lookups_rest.is_file():
        show_marc_exports = True

    lpath = shared_utils.getLockFpath("stats")
    if lpath.is_file():
        msg = "Background worker is RUNNING..."
        flash(msg, "info")

    return render_template(
        "manage.html",
        users=users,
        exports=exp_files,
        show_lookups=show_lookups_exports,
        show_marc=show_marc_exports,
        show_umls_exports=show_umls_exports,
    )


@app.route("/download/<fname>")
@login_required
def download(fname):

    if session["ugroup"] not in ["admin", "manager"]:
        msg = "Admin or Manager login required"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403
    else:
        return send_from_directory(
            shared_utils.get_instance_dir(app, "_data/out"), fname, as_attachment=True
        )


@app.route("/update_stats/<stat>", methods=["POST"])
@login_required
def update_stats(stat):

    if session["ugroup"] not in ["admin", "manager"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    if stat not in [
        "initial",
        "actual",
        "umls",
        "umls_all",
        "umls_raw",
        "lookups",
        "lookups_rest",
        "js_all",
        "js_parsers",
        "js_elastic",
        "xml_desc",
        "xml_qualif",
        "marc",
        "training_base",
        "training_notes",
    ]:
        msg = "Unknown params for update_stats"
        flash(msg, "danger")
        return render_template("errors/error_page.html", errcode=404, error=msg), 404

    # fpath = shared_utils.getStatsFpath(stat)
    lpath = shared_utils.getLockFpath("stats")
    worker = app.config["WORKER_HOST"]
    endpoint = shared_utils.getSparqlEndpoint()

    force = False
    if request.args.get("force"):
        force = True

    if lpath.is_file():
        msg = "Background worker is BUSY - please try again later."
        flash(msg, "warning")

        return redirect(ref_redirect())

    worker_check = checkWorker(worker)

    if worker_check == "ERROR":
        msg = "Background worker is NOT running/available !"
        flash(msg, "danger")

        return redirect(ref_redirect())

    api_check = checkApi(endpoint)

    if api_check == "ERROR":
        msg = "SPARQL endpoint is NOT running/available !"
        flash(msg, "warning")

        return redirect(ref_redirect())

    if stat in [
        "umls",
        "umls_all",
        "umls_raw",
        "js_all",
        "js_parsers",
        "js_elastic",
        "xml_desc",
        "xml_qualif",
        "training_base",
        "training_notes",
    ]:

        mtu.callWorker(export=stat)

    elif stat == "marc":
        params = {}
        params["marc"] = {}

        line_style = request.form.get("line_style", "mrk")
        if line_style in ["mrk", "line"]:
            params["marc"]["line_style"] = line_style

        tree_style = request.form.get("tree_style", "def")
        if tree_style in ["def", "daw"]:
            params["marc"]["tree_style"] = tree_style

        anglo_style = request.form.get("anglo_style", "no")
        if anglo_style in ["yes", "no"]:
            params["marc"]["anglo_style"] = anglo_style

        mtu.callWorker(export=stat, params=params)

    elif stat in ["initial", "actual", "all", "duplicates", "lookups", "lookups_rest"]:

        mtu.callWorker(stat=stat, force=force)

    else:
        msg = "Output stat not defined !"
        flash(msg, "warning")

        return redirect(ref_redirect())

    msg = "Process started ..."
    flash(msg, "success")

    return redirect(ref_redirect())


@app.route("/user/add", methods=["POST"])
@login_required
def add_user():
    if session["ugroup"] not in ["admin", "manager"]:
        abort(403)
    if request.method == "POST":
        username = request.form["uname"].replace("_", "")
        firstname = request.form["firstname"]
        lastname = request.form["lastname"]
        passwd = request.form["pswd"]
        ugroup = request.form["ugroup"]

        if ugroup not in app.config["ROLES"]:
            msg = "Bad role !"
            flash(msg, "warning")
            return (
                render_template("errors/error_page.html", errcode=403, error=msg),
                403,
            )

        email = request.form.get("email")
        phone = request.form.get("phone")

        params = {}
        params["insert"] = {}
        params["insert"].update({"firstname": firstname})
        params["insert"].update({"lastname": lastname})
        params["insert"].update({"role": ugroup})

        res = mdb.addUser(
            username, firstname, lastname, passwd, ugroup, phone=phone, email=email
        )

        if res:
            flash(res, "danger")
            app.logger.error(res + " - uname: " + username)
        else:
            flash("New user successfully added", "info")
            mdb.addAudit(
                session["uname"],
                userid=session["userid"],
                otype="user",
                opid=username,
                event="insert",
                params=json.dumps(params),
            )

        return redirect(url_for("manage"))


@app.route("/user/update", methods=["POST"])
@login_required
def update_user():
    if session["ugroup"] not in ["admin", "manager"]:
        abort(403)
    if request.method == "POST":
        username = request.form["uname"].replace("_", "")
        firstname = request.form["firstname"]
        lastname = request.form["lastname"]
        passwd = request.form["pswdnew"]
        uid = request.form["userid"]
        ugroup = request.form["ugroup"]
        action = request.form["action"]

        if ugroup not in app.config["ROLES"]:
            msg = "Bad role !"
            flash(msg, "warning")
            return (
                render_template("errors/error_page.html", errcode=403, error=msg),
                403,
            )

        email = request.form.get("email")
        phone = request.form.get("phone")

        params = {}
        params["changed"] = []

        if passwd:
            params["changed"].append("password")

        if action == "delete":
            res = mdb.deleteUser(uid)
        else:
            res = mdb.updateUser(
                username,
                firstname,
                lastname,
                passwd,
                ugroup,
                uid,
                phone=phone,
                email=email,
            )

        opid = str(uid) + "_" + username

        if res:
            flash(res, "danger")
            app.logger.error(res + " - uname: " + username)

        if action in ["delete", "update"]:
            params[action] = {}
            params[action].update({"firstname": firstname})
            params[action].update({"lastname": lastname})
            params[action].update({"role": ugroup})

        if action == "delete":
            flash("User " + uid + " successfully DELETED ", "secondary")
            mdb.addAudit(
                session["uname"],
                userid=session["userid"],
                otype="user",
                opid=opid,
                event=action,
                params=json.dumps(params),
            )

        elif action == "update":
            flash("User " + uid + " successfully UPDATED ", "success")
            mdb.addAudit(
                session["uname"],
                userid=session["userid"],
                otype="user",
                opid=opid,
                event=action,
                params=json.dumps(params),
            )

        return redirect(url_for("manage"))


@app.route("/login/", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def login():
    error = None
    login = False
    isadmin = None

    if session.get("logged_in"):
        return redirect(url_for("intro"))

    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        isadmin = request.form.get("isadmin")

        if isadmin == "yes":
            if username == app.config["ADMINNAME"] and check_pwd(
                password, app.config["ADMINPASS"]
            ):
                login = True
                password_hash = app.config["ADMINPASS"]
            else:
                error = "Invalid admin login or password"
                app.logger.warning(error + " - uname: " + username)
        else:
            udata = mdb.getUserPwd(username)

            if udata:
                if udata.get("passwd"):
                    login = check_pwd(password, udata["passwd"])
                    password_hash = udata["passwd"]

            if not login:
                error = "Invalid username or password"
                app.logger.warning(error + " - uname: " + username)

        if error is None and login:
            session["logged_in"] = True
            session["logged_user"] = username

            if isadmin == "yes":
                userid = 0
                session["uname"] = username
                session["fname"] = "Admin"
                session["ugroup"] = "admin"
                session["theme"] = app.config["DEFAULT_THEME"]

            else:
                udata = mdb.getUserData(username=username)
                userid = udata["id"]
                session["uname"] = username
                session["fname"] = udata["firstname"]
                session["ugroup"] = udata["ugroup"]

                if udata["theme"]:
                    session["theme"] = udata["theme"]
                else:
                    session["theme"] = app.config["DEFAULT_THEME"]

            session["userid"] = userid
            session["auth_version"] = get_auth_version(
                username, password_hash, session["ugroup"]
            )

            if session["ugroup"] in ["disabled", "locked"]:
                usergroup = session["ugroup"]
                session.clear()
                flash("Your account has been " + usergroup + ".", "warning")
                app.logger.warning(
                    "Disabled/Locked user login attempt : "
                    + username
                    + " - "
                    + usergroup
                )

                mdb.addAudit(
                    username,
                    userid=userid,
                    otype="user",
                    event="login",
                    tstate="failed",
                )
            else:
                mdb.addAudit(
                    username,
                    userid=userid,
                    otype="user",
                    event="login",
                    tstate="success",
                )
                app.session_interface.regenerate(session)
                return redirect(url_for("intro"))

        else:
            session.clear()
            session.pop("logged_in", None)
            flash("Bad login", "danger")

    return render_template("login.html")


@app.route("/logout/")
def logout():

    if session.get("logged_user") and session["ugroup"]:
        username = session["logged_user"]
        usergroup = session["ugroup"]

        if not session.get("theme"):
            theme = app.config["DEFAULT_THEME"]
        else:
            theme = session["theme"]

        if usergroup not in ["admin"]:
            mdb.updateUserTheme(session["userid"], theme)

        mdb.addAudit(
            username,
            userid=session["userid"],
            otype="user",
            opid=theme,
            event="logout",
            tstate="success",
        )

    session.clear()
    flash("Logout successful", "info")
    return redirect(url_for("login"))


# Functions, context_processors, etc.


def getObjType(dui):
    otype = "Descriptor"
    if dui.startswith("Q"):
        otype = "Qualifier"
    return otype


def checkWorker(worker):
    try:
        with closing(requests.get(worker, timeout=10)) as r:
            if r.status_code == 200:
                return "SUCCESS"
            else:
                app.logger.warning("Worker: %s \n\n %s", worker, r.status_code)
                return "ERROR"

    except requests.RequestException as err:
        app.logger.error("Worker: %s \n\n %s", worker, str(err))
        return "ERROR"


def checkApi(endpoint):

    headers = {"Content-Type": "application/sparql-query; charset=utf-8"}
    sparql = """
                SELECT ?subject ?predicate ?object
                WHERE {
                ?subject ?predicate ?object
                } LIMIT 5
             """

    try:
        with closing(
            requests.post(
                endpoint, headers=headers, data=sparql.encode("utf-8"), timeout=10
            )
        ) as r:
            if r.status_code == 200:
                return "SUCCESS"
            else:
                app.logger.warning("API: %s \n\n %s", endpoint, r.status_code)
                return "ERROR"

    except requests.RequestException as err:
        app.logger.error("API: %s \n\n %s", endpoint, str(err))
        return "ERROR"
