from flask import Blueprint, request
from flask import current_app as app

from shared.auth import public_api_only
from worker import services

api = Blueprint("worker", __name__)


@api.route("/")
def worker_index() -> str:
    return "MTW Worker API"


@api.route("/test")
@public_api_only()
def worker_test() -> str:
    return "MTW Worker API is NOT secured ! Debug: " + str(app.debug)


@api.route("/refresh_stats/<stat>", methods=["GET", "POST"])
@public_api_only()
def refresh_stats(stat: str) -> str:

    force = False
    if request.args.get("force"):
        force = True

    if stat in ["initial", "actual", "all", "duplicates", "lookups", "lookups_rest"]:

        app.logger.info("Stats gen started  ...")
        if services.refreshStats(stat, force=force) is False:
            return "ERROR"
        app.logger.info("Stats gen finished ...")

        return "OK"
    else:
        return "ERROR"


@api.route("/export_data/<export>", methods=["GET", "POST"])
@public_api_only()
def export_data(export: str) -> str:

    if export in [
        "umls",
        "umls_all",
        "umls_raw",
        "js_all",
        "js_parsers",
        "js_elastic",
        "xml_desc",
        "xml_qualif",
        "marc",
        "training_base",
        "training_notes",
    ]:

        app.logger.info("Export " + export + " started  ...")

        result = False
        if export in [
            "umls",
            "umls_all",
            "umls_raw",
            "training_base",
            "training_notes",
        ]:
            result = services.exportData(export)
        else:
            if request.method == "POST":
                if request.is_json:
                    if request.json.get(export):
                        result = services.exportLookup(
                            export, params=request.json.get(export)
                        )
                else:
                    result = services.exportLookup(export)
            else:
                result = services.exportLookup(export)

        if result is False:
            return "ERROR"
        app.logger.info("Export " + export + " finished ...")

        return "OK"
    else:
        return "ERROR"
