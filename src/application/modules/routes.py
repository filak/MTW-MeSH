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

from contextlib import closing, ExitStack
from mtw.locking import busy
from timeit import default_timer as timer
from urllib.parse import unquote, urlparse

from flask import current_app as app

from application.main import cache, limiter
from application.modules import database as mdb
from application.modules import rollback
from application.modules import term_lookup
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
    duplicates_sql = None
    tlist_check = tlist.lower()
    if tlist_check == "duplicates_sql":
        session["tlist"] = tlist
        duplicates_sql = term_lookup.duplicate_listing()
    elif tlist_check in [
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

    return render_template(
        "todo.html",
        tlist_check=tlist_check,
        tlist=tlist,
        hits=hits,
        duplicates_sql=duplicates_sql,
    )


@app.route("/new/list:<tlist>", methods=["GET"])
@login_required
def new_translations(tlist: str) -> str:
    """List current term and scope-note additions across MeSH years by date."""
    if tlist.lower() == "preferred":
        query = mdb.getNewlyTranslatedPreferredDuis()
        positions = {(dui, "", ""): index for index, dui in enumerate(query)}
        template = "reports/new_Preferred"
        list_title = "Preferred concepts: preferred terms"
    elif tlist.lower() == "nonpreferred":
        query = mdb.getNewlyTranslatedNonPreferredConcepts()
        positions = {
            (item["dui"], item["curi"], ""): index for index, item in enumerate(query)
        }
        template = "reports/new_nonPreferred"
        list_title = "Non-Preferred concepts: preferred terms"
    elif tlist.lower() in ("nonpreftermspreferred", "nonpreftermsnonpref"):
        query = mdb.getNewlyAddedNonPreferredTerms()
        positions = {
            (item["dui"], item["curi"], item["turi"]): index
            for index, item in enumerate(query)
        }
        template = "reports/new_nonPrefTerms"
        list_title = (
            "Preferred concepts: nonpreferred terms"
            if tlist.lower() == "nonpreftermspreferred"
            else "Non-Preferred concepts: nonpreferred terms"
        )
    elif tlist.lower() == "scopenote":
        query = mdb.getNewlyTranslatedScopeNoteConcepts()
        positions = {
            (item["dui"], item["curi"], ""): index for index, item in enumerate(query)
        }
        template = "reports/new_ScopeNote"
        list_title = "Preferred concepts: scope notes"
    elif tlist.lower() == "nonprefscopenote":
        query = mdb.getNewlyTranslatedScopeNoteConcepts()
        positions = {
            (item["dui"], item["curi"], ""): index for index, item in enumerate(query)
        }
        template = "reports/new_nonPrefScopeNote"
        list_title = "Non-Preferred concepts: scope notes"
    else:
        abort(404)

    hits = None
    if query:
        data = shared_sparql.getSparqlData(
            template,
            query=query,
            status="notpref" if tlist.lower() == "nonpreftermsnonpref" else "",
        )
        if data is None:
            abort(503)
        hits = sparql.parseSparqlData(data)
        if hits:
            hits["results"]["bindings"].sort(
                key=lambda row: positions[
                    (
                        row["d"]["repr"],
                        row.get("c", {}).get("value", ""),
                        row.get("term", {}).get("value", ""),
                    )
                ]
            )

    return render_template(
        "new_translations.html",
        hits=hits,
        list_title=list_title,
        list_category=tlist.lower(),
    )


@app.route("/update_clipboard/", defaults={"dui": ""}, methods=["POST"])
@app.route("/update_clipboard/dui:<dui>", methods=["POST"])
@login_required
def update_clipboard(dui):

    action = request.form.get("action")
    if action in ("lock", "unlock"):
        key = dui.replace("?", "").strip()
        if not re.fullmatch(r"[DQ][0-9]+", key):
            abort(400)
        with mtu.editing(), mtu.edit_lock("descriptor_" + key, "Descriptor is busy."):
            return _update_clipboard(dui)
    with mtu.edit_lock("clipboard_" + str(session["userid"]), "Clipboard is busy."):
        return _update_clipboard(dui)


def _update_clipboard(dui):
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
                    if dui in params["selected_check"]:
                        params["selected_check"].remove(dui)
                        params["selected"].pop(dui, None)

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
                _record_rdf_change(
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
                if audit and audit.get("apid"):
                    error = mdb.updateAuditResolved(
                        audit["apid"],
                        tstate="unlocked",
                        resolvedby=session["uname"],
                    )
                    if error:
                        _report_audit_failure(dui, "unlock")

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


def _report_audit_failure(dui: str, event: str) -> None:
    app.logger.error("RDF changed but audit write failed for %s (%s)", dui, event)
    flash(
        f"RDF changed for {dui} ({event}), but the audit record was not saved. "
        "Contact an administrator.",
        "danger",
    )


def _record_rdf_change(*, dui: str, event: str, **fields) -> bool:
    """Report a failed audit insert after a successful RDF write."""
    result = mdb.addAudit(
        session["uname"], userid=session["userid"], dui=dui, event=event, **fields
    )
    if result["status"] != "success":
        _report_audit_failure(dui, event)
        return False
    return True


def _is_proposal(*, default: bool) -> bool:
    """Only editors, managers and administrators can save these edits directly."""
    if session["ugroup"] not in ("admin", "manager", "editor"):
        return True
    value = request.form.get("propose")
    return value == "true" if value else default


def _flash_change(message: str, category: str, propose: bool) -> None:
    """Show successful proposals with a consistent prefix and alert category."""
    if propose:
        flash("Proposed: " + message, "info")
    else:
        flash(message, category)


@app.route("/update_concept/dui:<dui>/pref:<pref>", methods=["POST"])
@login_required
@mtu.editing()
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

    else:
        return redirect(url_for("search", dui=dui))

    with mtu.concept_edit_lock(concept), term_lookup.edit_session():
        form_changed = request.form["form_changed"].strip()
        propose = _is_proposal(default=action != "purge")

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
            if action != "insert":
                previous = params.get("old")
                if not previous or "terms" not in previous:
                    abort(503, "Cannot verify the current concept. Reload the page.")
                revision = request.form.get("concept_revision")
                if revision is not None and revision != mtu.revision(previous):
                    abort(409, "Concept changed. Reload the page.")
                owned = {term.get("rt") for term in previous["terms"]}
                if any(
                    t["operation"] != "insert" and t["turi"] not in owned
                    for t in term_list
                ):
                    abort(409, "The term no longer belongs to this concept.")
            elif any(t["operation"] != "insert" for t in term_list):
                abort(409, "A new concept cannot modify existing terms.")

            term_list, duplicates = mtu.filter_duplicate_terms(term_list)
            term_list, stored_duplicates = term_lookup.filter_conflicts(term_list, dui)
            duplicates.extend(stored_duplicates)
            if duplicates:
                warning = (
                    "Duplicate terms skipped: "
                    + "; ".join(dict.fromkeys(duplicates))
                    + "."
                )
                if not term_list or not mtu.has_unique_preferred_term(
                    params.get("old", {}).get("terms", []), term_list
                ):
                    warning += " No changes saved."
                    if term_list:
                        warning += " Select one valid preferred term."
                    flash(warning, "warning")
                    return redirect(url_for("search", dui=dui))
                flash(warning, "warning")

            result_ok = sparql.updateSparqlBatch(
                "concept",
                concept_list=concept_list,
                term_list=term_list,
                dui=dui,
                cache=cache,
            )

            if result_ok:
                params["new"] = mtu.getParamsForAudit(dui, concept, cui)
                if event != "purge_concept" and "terms" not in params["new"]:
                    _report_audit_failure(dui, event)
                    return redirect(url_for("search", dui=dui))
                # pp.pprint(params)

                try:
                    detail = mtu.getAuditDetail(event, params)
                except:  # noqa: E722
                    detail = event

                if propose:
                    tstate = "pending"
                elif action == "delete":
                    tstate = "deleted"
                elif action == "purge":
                    tstate = "purged"
                else:
                    tstate = "updated"

                if not _record_rdf_change(
                    label=label,
                    detail=detail,
                    opid=cui,
                    dui=dui,
                    event=event,
                    tstate=tstate,
                    params=json.dumps(params),
                ):
                    return redirect(url_for("search", dui=dui))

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
@mtu.editing()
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

    with (
        mtu.concept_identifier_lock(),
        mtu.concept_edit_lock(app.config["TARGET_NS"] + cui),
    ):
        return _allocate_cpid(dui, cui)


def _allocate_cpid(dui: str, cui: str):
    """Allocate an identifier while the caller holds the allocation lock."""
    fpath = app.config["pid_counter_file"]
    pid_counter = shared_utils.loadJsonFile(fpath)
    if not mtu.valid_counter(pid_counter):
        app.logger.error(
            "Invalid or missing concept counter. Restore the matching counter before allocation."
        )
        abort(503, "Cannot verify the concept counter. Contact an administrator.")
    cnt = pid_counter["cpid_count"] + 1
    issued = pid_counter["issued"]
    issued_for = pid_counter["issued_for"]

    prefix = app.config["PID_PREFIX_CONCEPT"] + app.config["TARGET_YEAR"]
    cpid = prefix + str(cnt).zfill(4)

    if cpid not in issued and cui not in issued_for:
        issued.append(cpid)
        issued_for.append(cui)
        pid_counter["cpid_count"] = cnt
        pid_counter["issued"] = issued
        pid_counter["issued_for"] = issued_for
        curi = app.config["TARGET_NS"] + cui

        cpid_result = shared_sparql.getSparqlData("get_cpid", query=cpid, concept=curi)
        if not (
            isinstance(cpid_result, dict)
            and isinstance(cpid_result.get("results"), dict)
            and isinstance(cpid_result["results"].get("bindings"), list)
        ):
            app.logger.error("Cannot verify identifier uniqueness for %s", cpid)
            abort(
                503, description="Cannot verify identifier uniqueness. Try again later."
            )
        if cpid_result["results"]["bindings"]:
            msg = "Identifier already exists in RDF. Check the concept counter before retrying."
            flash(msg, "danger")
            app.logger.error(f"[add_cpid] {msg} : {cpid} for {curi}")
            return redirect(ref_redirect())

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
            try:
                shared_utils.writeJsonFile(fpath, pid_counter)
            except OSError:
                app.logger.error(
                    "RDF identifier %s assigned to %s but counter publication failed. Reconcile before retrying.",
                    cpid,
                    curi,
                )
                abort(
                    503,
                    "RDF changed but the counter was not saved. Contact an administrator.",
                )
            if not _record_rdf_change(
                otype="concept",
                detail=dui,
                label=cpid,
                opid=cui,
                dui=dui,
                event="create_pid",
                tstate="updated",
            ):
                return redirect(ref_redirect())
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
@mtu.editing()
def update_note(dui):

    if session["ugroup"] in ["viewer", "disabled", "locked"]:
        msg = "Insufficient priviledges"
        flash(msg, "warning")
        app.logger.warning(f"[update_note] {dui} : {msg}")
        return render_template("errors/error_page.html", errcode=403, error=msg), 403

    _require_descriptor_edit(dui)
    with mtu.edit_lock("descriptor_" + dui, "Descriptor is busy."):
        return _save_descriptor_note(dui)


def _save_descriptor_note(dui):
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
            tnoteo = sparql.note_value(duri, predicate, app.config["TARGET_LANG"])
            if tnoteo is None:
                abort(503, "Cannot read the current note.")
            if request.form["tnote_original"].replace("\r\n", "\n") != tnoteo.replace(
                "\r\n", "\n"
            ):
                abort(409, "Descriptor note changed. Reload the page.")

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
                expected=tnoteo,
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

                if _record_rdf_change(
                    otype="descriptor",
                    opid=dui,
                    dui=dui,
                    label=label,
                    detail=detail,
                    event=event,
                    params=json.dumps(params),
                ):
                    flash(predicate + " UPDATED : " + dui, "success")
            elif resp_ok:
                detail = predicate + " DELETE"
                params["old"] = tnoteo
                params["new"] = ""

                if _record_rdf_change(
                    otype="descriptor",
                    opid=dui,
                    dui=dui,
                    label=label,
                    detail=detail,
                    event="delete_note",
                    tstate="deleted",
                    params=json.dumps(params),
                ):
                    flash(predicate + " DELETED : " + dui, "secondary")
            else:
                msg = "Update note FAILED for : " + dui + " - " + predicate
                flash(msg, "warning")
                app.logger.warning(msg)

    return redirect(url_for("search", dui=dui, tab="notes"))


@app.route("/update_scopenote/dui:<dui>", methods=["POST"])
@login_required
@mtu.editing()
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
        propose = _is_proposal(default=False)

        with mtu.concept_edit_lock(concept):
            _save_concept_notes(dui, concept, cui, label, propose)

    return redirect(url_for("search", dui=dui))


def _save_concept_notes(
    dui: str, concept: str, cui: str, label: str, propose: bool
) -> None:
    target = app.config["TARGET_LANG"]
    fields = (
        ("source_note", "sourceNote", target, "Source note"),
        ("scnt", "scopeNoteTrx", target, "ScopeNoteTrx"),
        ("scne", "scopeNote", "en", "English ScopeNote"),
    )
    changes = []
    for field, kind, lang, title in fields:
        force = field == "scnt" and request.form.get("scnt_update_force") == "on"
        if not force and request.form.get(field + "_changed") != "true":
            continue
        predicate = "sourceNote" if kind == "sourceNote" else "scopeNote"
        value = mtu.sanitize_input(request.form[field])
        original = request.form.get(field + "_original", "")
        old = sparql.note_value(concept, predicate, lang)
        if old is None:
            flash(
                "Cannot read the current note from RDF. No changes were saved.",
                "warning",
            )
            return
        if original.replace("\r\n", "\n") != old.replace("\r\n", "\n"):
            flash(
                f"{title} changed since you opened the form. Reload the page. No changes were saved.",
                "warning",
            )
            return
        if kind == "sourceNote" and value == mtu.sanitize_input(old, normalize=False):
            continue
        changes.append((kind, title, predicate, lang, old, value))

    for kind, title, predicate, lang, old, value in changes:
        if not sparql.updateTriple(
            template="note",
            insert=bool(value),
            uri=concept,
            predicate=predicate,
            value=value,
            lang=lang,
            dui=dui,
            cache=cache,
            expected=old,
        ):
            flash(
                f"Cannot confirm the change to {title}. Reload the page and check the note.",
                "warning",
            )
            return
        operation = "delete" if not value else "update" if old else "insert"
        detail = kind
        if kind != "sourceNote":
            detail += {"insert": " NEW", "delete": " DELETE", "update": ""}[operation]
        params = dict(
            cui=cui,
            curi=concept,
            predicate=predicate,
            lang=lang,
            old=old,
            new=value,
            rdf_verified=True,
        )
        if _record_rdf_change(
            label=label,
            detail=detail,
            opid=cui,
            dui=dui,
            event=operation + "_" + kind,
            tstate="pending" if propose else "updated" if value else "deleted",
            params=json.dumps(params),
        ):
            _flash_change(
                title + (" UPDATED" if value else " DELETED"),
                "success" if value else "secondary",
                propose,
            )


@app.route("/update_audit/", methods=["POST"])
@login_required
@mtu.editing()
def update_audit():

    if session["ugroup"] not in ["admin", "manager", "editor"]:
        abort(403)

    if shared_utils.getLockFpath("lockdb").is_file():
        abort(403)

    dui = request.form["dui"].replace("?", "").strip()
    apid = request.form["apid"].strip()
    appr = request.form["approved"].strip()
    if not dui or appr not in ("true", "false"):
        abort(400)
    cui = request.form.get("cui", "").strip()
    note = request.form.get("anote", "").strip()
    backlink = request.form.get("backlink", "").strip()

    with mtu.proposal_lock(apid), ExitStack() as edits:
        try:
            audit = mdb.getAuditRecord(apid)
        except mdb.AuditConflict:
            abort(
                409,
                "Multiple audit records have this identifier. Contact an administrator.",
            )

        if not audit:
            msg = "Update FAILED : No Audit record found for : " + apid
            flash(msg, "danger")
            app.logger.error(msg)
            return redirect(url_for("search", dui=dui))

        if (
            audit["tstate"] != "pending"
            or audit.get("resolvedby")
            or audit["otype"] not in ("concept", "descriptor")
        ):
            abort(409, "This record is not a pending translation proposal.")
        event = audit["event"]

        if appr == "true":
            tstate = "approved"
        else:
            tstate = "rejected"

        rollback_message = None
        if tstate == "rejected" and event in rollback.AUTOMATIC_EVENTS:
            try:
                rollback_message = rollback.reverse_proposal(audit, cache, edits)
            except rollback.RollbackCancelled as error:
                flash(
                    f"Automatic rollback cancelled. {error} The proposal remains pending.",
                    "warning",
                )
                return redirect(url_for("search", dui=audit["dui"], tab="history"))

        try:
            upd_err = mdb.updateAuditResolved(
                apid, tstate=tstate, resolvedby=session["uname"], note=note
            )
        except mdb.AuditConflict:
            if rollback_message:
                _report_audit_failure(audit["dui"], event)
                abort(
                    409,
                    "RDF changed but the audit decision conflicted. Contact an administrator.",
                )
            abort(409, "The proposal changed. Reload the page.")

        if upd_err:
            if rollback_message:
                _report_audit_failure(audit["dui"], event)
                return redirect(url_for("search", dui=dui))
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

    year = request.args.get("year", type=int)
    if year not in target_years:
        year = None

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

    year = request.args.get("year", type=int)
    if year is not None and year not in mdb.getTargetYears():
        year = None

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
        pending = mdb.getAuditPending(userid=userid, event=event, targetyear=year)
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

    year = year or request.args.get("year")
    if year not in {str(yr) for yr in target_years}:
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

        with mtu.edit_lock("maintenance", "An edit is in progress. Try again later."):
            flag = shared_utils.getLockFpath("lockdb")
            if lockdb:
                flag.touch(exist_ok=True)
            mpath = shared_utils.getTempFpath("admin-msg", year=False)
            shared_utils.writeJsonFile(
                mpath, dict(show=msg_show, text=msg_text, head=msg_head)
            )
            if not lockdb:
                flag.unlink(missing_ok=True)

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
    if busy(lpath):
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

    if busy(lpath):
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
            username,
            firstname,
            lastname,
            passwd,
            ugroup,
            phone=phone,
            email=email,
            audit=dict(
                username=session["uname"],
                userid=session["userid"],
                opid=username,
                event="insert",
                params=json.dumps(params),
            ),
        )

        if res:
            flash(res, "danger")
            app.logger.error(res + " - uname: " + username)
        else:
            flash("New user successfully added", "info")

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

        if action not in ("delete", "update"):
            abort(400)
        params[action] = dict(firstname=firstname, lastname=lastname, role=ugroup)
        audit = dict(
            username=session["uname"],
            userid=session["userid"],
            opid=str(uid) + "_" + username,
            event=action,
            params=json.dumps(params),
        )
        if action == "delete":
            res = mdb.deleteUser(uid, audit=audit)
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
                audit=audit,
            )
        if res:
            flash(res, "danger")
            app.logger.error(res + " - uname: " + username)
        elif action == "delete":
            flash("User " + uid + " successfully DELETED ", "secondary")
        else:
            flash("User " + uid + " successfully UPDATED ", "success")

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


@app.route("/logout/", methods=["POST"])
@login_required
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
