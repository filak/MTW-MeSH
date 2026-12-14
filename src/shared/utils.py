"""Configuration, paths, and data helpers shared by both processes."""

import configparser
import csv
import gzip
import json
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from flask import abort
from flask import current_app as app


def get_instance_dir(app, file_path):
    if app.config.get("MTW_INSTANCE_DIR"):
        datadir = os.path.normpath(app.config["MTW_INSTANCE_DIR"])
    elif getattr(sys, "frozen", False):
        datadir = os.path.normpath(
            os.path.join(os.path.dirname(sys.executable), "instance")
        )
    else:
        datadir = os.path.normpath(app.instance_path)
    if file_path:
        return os.path.normpath(os.path.join(datadir, file_path))
    else:
        return datadir


def getConfig(cfg_file, admin=False):
    cpath = Path(cfg_file)
    if not cpath.is_file():
        error = "Missing config file : " + str(cfg_file)
        app.logger.error(error)
        print("ERROR: " + error)
        if admin:
            print("Run the set-mtw-admin tool !")
        return
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read(cpath, encoding="utf-8")
        return config

    except Exception as err:
        error = "Problem reading config file : " + str(cfg_file) + " : " + str(err)
        app.logger.error(error)
        print("ERROR: " + error)


def getAdminConfValue(conf, worker_only=False, fp=""):
    try:
        d = {}
        if worker_only:
            d["API_KEY"] = conf.get("worker", "API_KEY")
        else:
            d["ADMINNAME"] = conf.get("adminconf", "ADMINNAME")
            d["ADMINPASS"] = conf.get("adminconf", "ADMINPASS")
            d["SECRET_KEY"] = conf.get("adminconf", "SECRET_KEY")
            d["API_KEY"] = conf.get("worker", "API_KEY")
        return d

    except configparser.Error as pe:
        error = "Problem parsing Admin config file : " + fp + " : " + str(pe)
        app.logger.error(error)
        print("ERROR: " + error)

    except Exception as err:
        error = "Problem reading Admin config file : " + fp + " : " + str(err)
        app.logger.error(error)
        print("ERROR: " + error)


def getLocalConfValue(conf, fp=""):
    try:
        d = {}
        section = "appconf"
        for key, val in json.loads(conf.get(section, "CACHING", fallback={})).items():
            d[key] = val

        for key, val in json.loads(conf.get(section, "SESSIONS", fallback={})).items():
            d[key] = val

        d["SERVER_NAME"] = conf.get(section, "SERVER_NAME", fallback=None)
        from shared.database_config import database_settings

        d.update(database_settings(conf))

        d["DEFAULT_THEME"] = conf.get(section, "DEFAULT_THEME", fallback="slate")
        d["TARGET_YEAR"] = conf.get(section, "TARGET_YEAR")
        new_after = conf.get(section, "NEW_AFTER", fallback="").strip()
        d["NEW_AFTER"] = None
        if new_after:
            try:
                start_date = date.fromisoformat(new_after)
                if start_date.isoformat() != new_after:
                    raise ValueError
            except ValueError as exc:
                raise ValueError("NEW_AFTER must use a valid YYYY-MM-DD date") from exc
            d["NEW_AFTER"] = datetime.combine(
                start_date, datetime.min.time(), tzinfo=timezone.utc
            )
        d["PREV_YEAR_DEF"] = conf.get(section, "PREV_YEAR_DEF")
        d["PREV_YEARS"] = conf.get(section, "PREV_YEARS").strip().split(",")
        d["REVISED_AFTER"] = conf.get(section, "REVISED_AFTER")
        d["CREATED_AFTER"] = conf.get(section, "CREATED_AFTER")
        d["MARC_LIBCODE"] = conf.get(section, "MARC_LIBCODE", fallback="LIB")
        d["MARC_CATCODE"] = conf.get(section, "MARC_CATCODE", fallback="CAT")
        d["MARC_MESHCODE"] = conf.get(section, "MARC_MESHCODE", fallback="xxmesh")
        d["MARC_LINE"] = conf.get(section, "MARC_LINE", fallback="mrk")
        d["MARC_TREE"] = conf.get(section, "MARC_TREE", fallback="def")
        d["MARC_ANGLO"] = conf.get(section, "MARC_ANGLO", fallback="no")
        d["REFRESH_AFTER"] = int(conf.get(section, "REFRESH_AFTER", fallback=30))
        d["LOGOUT_AFTER"] = int(conf.get(section, "LOGOUT_AFTER", fallback=30))
        d["CLIPBOARD_SIZE"] = int(conf.get(section, "CLIPBOARD_SIZE", fallback=20))
        d["AUT_LINK"] = conf.get(
            section,
            "AUT_LINK",
            fallback=f"{app.config['APPLICATION_ROOT'].rstrip('/')}/search/ui:%s",
        )
        d["PID_PREFIX_CONCEPT"] = conf.get(section, "PID_PREFIX_CONCEPT", fallback="F")

        d["CSRF_COOKIE_NAME"] = conf.get(
            "appconf", "CSRF_COOKIE_NAME", fallback="_csrf_token"
        )
        d["CSRF_HEADER_NAME"] = conf.get(
            "appconf", "CSRF_HEADER_NAME", fallback="X-CSRFToken"
        )
        d["CSRF_COOKIE_SECURE"] = conf.getboolean(
            "appconf", "CSRF_COOKIE_SECURE", fallback=True
        )

        d["GCSP"] = json.loads(conf.get(section, "GCSP"))
        d["CHAR_NORM_FILE"] = conf.get(
            section, "CHAR_NORM_FILE", fallback="norm_chars_table.tsv.txt"
        )
        d["MESH_BROWSER_LINK"] = conf.get(
            section,
            "MESH_BROWSER_LINK",
            fallback="https://meshb.nlm.nih.gov/record/ui?ui=%s",
        )
        d["USE_PROP_LISTS"] = conf.getboolean(section, "USE_PROP_LISTS", fallback=False)

        section = "sparqlconf"
        d["SPARQL_HOST"] = conf.get(
            section, "SPARQL_HOST", fallback="http://127.0.0.1:3030/"
        )
        d["SPARQL_DATASET"] = conf.get(section, "SPARQL_DATASET", fallback="mesh")
        d["MESH_RDF"] = conf.get(
            section, "MESH_RDF", fallback="https://id.nlm.nih.gov/mesh/sparql"
        )
        d["MESH_WEB"] = conf.get(
            section, "MESH_WEB", fallback="https://id.nlm.nih.gov/mesh/"
        )
        d["SOURCE_NS"] = conf.get(
            section, "SOURCE_NS", fallback="http://id.nlm.nih.gov/mesh/"
        )
        d["SOURCE_NS_VOCAB"] = conf.get(
            section, "SOURCE_NS_VOCAB", fallback="http://id.nlm.nih.gov/mesh/vocab#"
        )
        d["TARGET_LANG"] = conf.get(section, "TARGET_LANG")
        d["TARGET_NS"] = conf.get(section, "TARGET_NS")
        d["TRX_NS_VOCAB"] = conf.get(
            section, "TRX_NS_VOCAB", fallback="http://www.medvik.cz/schema/mesh/vocab/#"
        )

        section = "flowconf"
        d["ROLES"] = conf.get(section, "ROLES").replace("\n", "").strip().split(",")
        d["DESC_NOTES"] = (
            conf.get(section, "DESC_NOTES").replace("\n", "").strip().split(",")
        )
        d["TRX_NOTES"] = (
            conf.get(section, "TRX_NOTES").replace("\n", "").strip().split(",")
        )

        section = "worker"
        d["WORKER_HOST"] = conf.get(
            section, "WORKER_HOST", fallback="http://127.0.0.1:5903/"
        )
        d["WORKER_HEADER"] = conf.get(
            section, "WORKER_HEADER", fallback="x-mdv-api-token"
        )
        d["API_SCOPE"] = conf.get(section, "API_SCOPE", fallback="mtw_api_worker")
        d["API_STATUS"] = conf.get(section, "API_STATUS", fallback="public").lower()
        if d["API_STATUS"] not in ("public", "private"):
            raise ValueError("[worker] API_STATUS must be public or private")
        d["API_MAX_AGE"] = int(conf.get(section, "API_TOKEN_MAX_AGE", fallback=10))
        d["API_TIMEOUT"] = int(conf.get(section, "API_TIMEOUT", fallback=10))

        d["MESH_TREE"] = loadJsonFile(
            get_instance_dir(app, "conf/mesh_tree_top_" + d["TARGET_LANG"] + ".json")
        )
        d["CHAR_NORM_PATH"] = get_instance_dir(app, "conf/" + d["CHAR_NORM_FILE"])

        char_list = readDataTsv(d["CHAR_NORM_PATH"])
        d["CHAR_NORM_MAP"] = getCharMap(char_list)
        return d

    except configparser.Error as pe:
        error = "Parsing local config file : " + fp + " : " + str(pe)
        app.logger.error(error)
        print("ERROR: " + error)

    except Exception as err:
        error = "Problem reading local config file : " + fp + " : " + str(err)
        app.logger.error(error)
        print("ERROR: " + error)


def getSparqlEndpoint(sufix="query"):
    return app.config["SPARQL_HOST"] + app.config["SPARQL_DATASET"] + "/" + sufix


def safe_join(base_dir, *paths):

    base_path = Path(base_dir).resolve()
    final_path = (base_path / Path(*paths)).resolve()

    if not final_path.is_relative_to(base_path):
        abort(403, "Forbidden: Unsafe file path")

    return final_path


def getStatsFpath(stat, ext="json", params=None, target_year=None):

    if not params:
        params = {}

    if ext == "marc":
        ext = params.get("tree_style", "") + ".txt"
        stat += "_" + params.get("line_style", "")

    if not target_year:
        target_year = app.config["TARGET_YEAR"]

    return safe_join(get_instance_dir(app, "_data/out"), f"{target_year}_{stat}.{ext}")


def getLockFpath(stat):
    return Path(app.config["TEMP_DIR"], "_" + stat + ".lock")


def getTempFpath(fname, ext="json", subdir="", year=True):

    if year:
        target_year = app.config["TARGET_YEAR"] + "_"
    else:
        target_year = ""

    return Path(app.config["TEMP_DIR"], subdir, target_year + fname + "." + ext)


def fileOld(fpath, interval_min):
    if fpath.is_file():
        updated = fpath.stat().st_mtime

        if updated:
            now = time.time()
            elapsed_min = (now - updated) / 60

            if elapsed_min >= interval_min:
                return True
    else:
        return True


def writeTempLock(lpath, stat, *, exclusive: bool = False):
    # print('writing lock')
    try:
        with open(str(lpath), mode="x" if exclusive else "w", encoding="utf-8") as ft:
            ft.write(stat)
        return True
    except:  # noqa: E722
        return False


def delTempLock(lpath):
    # print('removing lock')
    try:
        lpath.unlink()
        return True
    except:  # noqa: E722
        return False


def writeJsonFile(fpath, data, comp=False):
    if comp:
        with gzip.open(str(fpath) + ".gz", mode="wt", encoding="utf-8") as ft:
            ft.write(json.dumps(data))
    else:
        with open(str(fpath), mode="w", encoding="utf-8") as ft:
            ft.write(json.dumps(data))


def loadJsonFile(fpath, default=None):
    try:
        with open(str(fpath), mode="r", encoding="utf-8") as json_file:
            return json.load(json_file)
    except:  # noqa: E722
        return default


def normalize_str(text, skip_normalization=False, clear_escaping=False):
    if text:
        if not skip_normalization:
            for src, trg in app.config["CHAR_NORM_MAP"]:
                text = text.replace(src, trg)
        if clear_escaping:
            text = text.replace('\\"', '"')
    return text


def getLangCodeUmls(lang_tag, lower=False):
    lang_dict = {
        "cs": "CZE",
        "fr": "FRE",
        "de": "GER",
        "it": "ITA",
        "no": "NOR",
        "pt": "POR",
        "hr": "HRV",
        "es": "SPA",
    }
    if lower:
        return lang_dict.get(lang_tag, "XXX").lower()
    else:
        return lang_dict.get(lang_tag, "XXX")


def readDataTsv(input_file):

    fext = os.path.splitext(input_file)[1]
    tsv_file = None
    data = []

    try:
        if fext == ".gz":
            with gzip.open(input_file, mode="rt", encoding="utf-8") as fh:
                tsv_file = csv.reader(fh, delimiter="\t", quotechar=None)
                for line in tsv_file:
                    if len(line):
                        if line[0].startswith("#") or line[0].startswith("Code"):
                            pass
                        else:
                            data.append(line)

        if fext == ".txt":
            with open(input_file, mode="r", encoding="utf-8") as fh:
                tsv_file = csv.reader(fh, delimiter="\t", quotechar=None)
                for line in tsv_file:
                    if len(line):
                        if line[0].startswith("#") or line[0].startswith("Code"):
                            pass
                        else:
                            data.append(line)

    except:  # noqa: E722
        print("ERROR reading file : ", input_file)
        raise

    return data


def getChar(code):
    return chr(int(code[2:], 16))


def getCharMap(char_list):
    char_map = []
    for item in char_list:
        Code, CharName, ReplCode, ReplChar = item
        src = getChar(Code)
        trg = None
        if ReplCode == "None":
            trg = ""
        elif ReplCode == "str":
            trg = ReplChar
        else:
            trg = getChar(ReplCode)
        char_map.append((src, trg))

    return char_map
