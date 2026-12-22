"""MTW database services. Preserve existing function and result contracts."""

import json
import re
import uuid
from flask import current_app as app
from sqlalchemy import delete, func, insert, literal_column, select, union, update
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import BadRequest
from application.modules.auth import hash_pwd
from application.modules.extensions import db
from application.modules.models import Audit, User
from shared.sparql_terms import resource as validate_resource

_AUDIT_FIELDS = (
    "dui",
    "opid",
    "userid",
    "username",
    "targetyear",
    "event",
    "tstate",
    "otype",
    "apid",
    "detail",
    "label",
    "created",
    "updated",
    "params",
    "resolvedby",
    "note",
)


def _rows(statement):
    return [dict(row) for row in db.session.execute(statement).mappings()]


def _first(statement):
    row = db.session.execute(statement).mappings().first()
    return dict(row) if row is not None else None


def _audit_select(fields=_AUDIT_FIELDS):
    return select(*(getattr(Audit, field) for field in fields))


class AuditConflict(Exception):
    """A proposal decision requires exactly one pending audit record."""


def _write(statement, *, require_one=False, audit=None, existing_user=False):
    try:
        result = db.session.execute(statement)
        if require_one and result.rowcount != 1:
            db.session.rollback()
            raise AuditConflict
        if existing_user and result.rowcount != 1:
            db.session.rollback()
            return "The user changed or no longer exists. Reload the page."
        if audit is not None:
            db.session.execute(
                insert(Audit).values(
                    **audit,
                    otype="user",
                    apid=str(uuid.uuid4()),
                    targetyear=app.config["TARGET_YEAR"],
                    detail="",
                    label="",
                    dui="",
                    tstate="updated",
                )
            )
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        app.logger.error("Database write failed (%s)", type(error).__name__)
        return "Database error : " + type(error).__name__


def _year(targetyear):
    return targetyear or app.config["TARGET_YEAR"]


def _translation_filter():
    return Audit.otype.in_(("concept", "descriptor"))


def _ordered(statement, column, sort, limit):
    if sort not in ("asc", "desc"):
        raise ValueError("sort must be asc or desc")
    order = column.asc() if sort == "asc" else column.desc()
    return statement.order_by(order).limit(max(0, min(limit, 500)))


def addUser(
    username, firstname, lastname, passwd, ugroup, phone="", email="", *, audit=None
):
    if passwd:
        passwd = hash_pwd(passwd)
    return _write(
        insert(User).values(
            username=username,
            firstname=firstname,
            lastname=lastname,
            passwd=passwd,
            ugroup=ugroup,
            phone=phone,
            email=email,
        ),
        audit=audit,
    )


def addAudit(
    username,
    userid=0,
    otype="concept",
    detail="",
    label="",
    opid="",
    dui="",
    event="",
    tstate="updated",
    params="",
):
    apid = str(uuid.uuid4())
    error = _write(
        insert(Audit).values(
            username=username,
            userid=userid,
            otype=otype,
            detail=detail,
            label=label,
            opid=opid,
            dui=dui,
            event=event,
            tstate=tstate,
            params=params,
            apid=apid,
            targetyear=app.config["TARGET_YEAR"],
        )
    )
    return (
        {"status": "failed", "error": error}
        if error
        else {"status": "success", "apid": apid}
    )


def updateUser(
    username,
    firstname,
    lastname,
    passwd,
    ugroup,
    userid,
    phone="",
    email="",
    *,
    audit=None,
):
    values = dict(
        username=username,
        firstname=firstname,
        lastname=lastname,
        ugroup=ugroup,
        phone=phone,
        email=email,
    )
    if passwd:
        values["passwd"] = hash_pwd(passwd)
    return _write(
        update(User).where(User.id == userid).values(**values),
        existing_user=True,
        audit=audit,
    )


def updateUserTheme(userid, theme):
    if theme:
        return _write(update(User).where(User.id == userid).values(theme=theme))


def updateUserParams(userid, params):
    return _write(update(User).where(User.id == userid).values(params=params))


def updateAuditResolved(apid, tstate="", resolvedby="", note=""):
    statement = (
        update(Audit)
        .where(Audit.apid == apid)
        .values(tstate=tstate, resolvedby=resolvedby, note=note)
    )
    if tstate in ("approved", "rejected"):
        statement = statement.where(
            _translation_filter(),
            Audit.tstate == "pending",
            Audit.resolvedby.is_(None) | (Audit.resolvedby == ""),
        )
        return _write(statement, require_one=True)
    return _write(statement)


def getUserPwd(username):
    return _first(select(User.passwd).where(User.username == username).limit(1))


def getUserAuthState(userid: int | None) -> dict | None:
    """Select fresh scalar values, without relying on the ORM identity map."""
    if userid is None:
        return None
    return _first(
        select(User.username, User.passwd, User.ugroup).where(User.id == userid)
    )


def getUserData(userid=None, username=None):
    statement = select(
        User.id,
        User.firstname,
        User.lastname,
        User.ugroup,
        User.theme,
        User.params,
        User.updated,
    )
    if userid is not None and (userid or userid == 0):
        statement = statement.where(User.id == userid)
    elif username:
        statement = statement.where(User.username == username)
    else:
        return None
    return _first(statement.limit(1))


def getUsers(userid=None):
    statement = select(
        User.id,
        User.username,
        User.firstname,
        User.lastname,
        User.ugroup,
        User.phone,
        User.email,
        User.updated,
    )
    if userid:
        statement = statement.where(User.id == userid).limit(1)
    else:
        statement = statement.order_by(User.id)
    return _rows(statement)


def getTargetYears():
    return list(
        db.session.scalars(
            select(Audit.targetyear)
            .where(_translation_filter())
            .distinct()
            .order_by(Audit.targetyear)
        )
    )


def getNewlyTranslatedPreferredDuis() -> list[str]:
    """Return descriptors by latest preferred translation addition, newest first."""
    statement = (
        select(Audit.dui)
        .where(
            Audit.otype == "concept",
            Audit.event == "update_concept",
            Audit.detail.like("NEW => %"),
            Audit.tstate.in_(("updated", "pending", "approved")),
            Audit.dui.is_not(None),
            Audit.dui != "",
        )
        .group_by(Audit.dui)
        .order_by(func.max(Audit.created).desc(), Audit.dui)
        .limit(1000)
    )
    if app.config.get("NEW_AFTER") is not None:
        statement = statement.where(Audit.created >= app.config["NEW_AFTER"])
    return list(db.session.scalars(statement))


def getNewlyTranslatedNonPreferredConcepts() -> list[dict[str, str]]:
    """Return source concept additions from audit snapshots, newest first."""
    statement = (
        select(Audit.dui, Audit.opid, Audit.params)
        .where(
            Audit.otype == "concept",
            Audit.event == "update_concept",
            Audit.tstate.in_(("updated", "pending", "approved")),
            Audit.dui.is_not(None),
            Audit.dui != "",
            Audit.params.is_not(None),
        )
        .order_by(Audit.created.desc(), Audit.dui, Audit.opid, Audit.id.desc())
        .limit(1000)
    )
    if app.config.get("NEW_AFTER") is not None:
        statement = statement.where(Audit.created >= app.config["NEW_AFTER"])
    target_lang = app.config["TARGET_LANG"].lower()

    def has_preferred_term(terms: list) -> bool:
        return any(
            isinstance(term, dict)
            and term.get("ttype") == "B"
            and isinstance(term.get("prefLabel"), str)
            and term["prefLabel"].strip()
            and str(term.get("lang", "")).lower() == target_lang
            for term in terms
        )

    result = []
    seen = set()
    for row in _rows(statement):
        if not re.fullmatch(r"M[0-9]{6,9}", row["opid"] or ""):
            continue
        try:
            params = json.loads(row["params"])
        except (ValueError, TypeError):
            continue
        if not isinstance(params, dict):
            continue
        curi = app.config["SOURCE_NS"] + row["opid"]
        if params.get("curi") != curi:
            continue
        old, new = params.get("old"), params.get("new")
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        if "preferredConcept" in (old.get("rel"), new.get("rel")):
            continue
        old_terms, new_terms = old.get("terms"), new.get("terms")
        if not isinstance(old_terms, list) or not isinstance(new_terms, list):
            continue
        if not all(
            isinstance(term, dict)
            and term.get("ttype") in ("B", "N")
            and isinstance(term.get("prefLabel"), str)
            and isinstance(term.get("lang"), str)
            for term in old_terms + new_terms
        ):
            continue
        key = (row["dui"], curi)
        if (
            key not in seen
            and not has_preferred_term(old_terms)
            and has_preferred_term(new_terms)
        ):
            result.append({"dui": row["dui"], "curi": curi})
            seen.add(key)
    return result


def _parse_term_snapshot(row):
    if not re.fullmatch(r"M[0-9]{6,9}", row["opid"] or ""):
        return None
    try:
        params = json.loads(row["params"])
    except (ValueError, TypeError):
        return None
    curi = app.config["SOURCE_NS"] + row["opid"]
    if not isinstance(params, dict) or params.get("curi") != curi:
        return None
    old, new = params.get("old"), params.get("new")
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    old_terms, new_terms = old.get("terms"), new.get("terms")
    if not isinstance(old_terms, list) or not isinstance(new_terms, list):
        return None
    if not all(
        isinstance(term, dict)
        and term.get("ttype") in ("B", "N")
        and isinstance(term.get("prefLabel"), str)
        and isinstance(term.get("lang"), str)
        and isinstance(term.get("rt"), str)
        for term in old_terms + new_terms
    ):
        return None
    try:
        for term in old_terms + new_terms:
            validate_resource(term["rt"])
    except BadRequest:
        return None
    return curi, old_terms, new_terms


def getNewlyAddedNonPreferredTerms() -> list[dict[str, str]]:
    """Return added target nonpreferred term IDs from valid audit snapshots."""
    statement = (
        select(Audit.dui, Audit.opid, Audit.params)
        .where(
            Audit.otype == "concept",
            Audit.event == "update_concept",
            Audit.tstate.in_(("updated", "pending", "approved")),
            Audit.dui.is_not(None),
            Audit.dui != "",
            Audit.params.is_not(None),
        )
        .order_by(Audit.created.desc(), Audit.dui, Audit.opid, Audit.id.desc())
        .limit(1000)
    )
    if app.config.get("NEW_AFTER") is not None:
        statement = statement.where(Audit.created >= app.config["NEW_AFTER"])
    result = []
    seen = set()
    for row in _rows(statement):
        snapshot = _parse_term_snapshot(row)
        if snapshot is None:
            continue
        curi, old_terms, new_terms = snapshot
        old_uris = {term["rt"] for term in old_terms}
        for term in new_terms:
            key = (row["dui"], curi, term["rt"])
            if (
                term["ttype"] == "N"
                and term["lang"].lower() == app.config["TARGET_LANG"].lower()
                and term["prefLabel"].strip()
                and term["rt"] not in old_uris
                and key not in seen
            ):
                result.append({"dui": row["dui"], "curi": curi, "turi": term["rt"]})
                seen.add(key)
                if len(result) == 1000:
                    return result
    return result


def getNewlyTranslatedScopeNoteConcepts() -> list[dict[str, str]]:
    """Return source concepts by latest translated scope-note addition."""
    statement = (
        select(Audit.dui, Audit.opid)
        .where(
            Audit.otype == "concept",
            Audit.event == "insert_scopeNoteTrx",
            Audit.tstate.in_(("updated", "pending", "approved")),
            Audit.dui.is_not(None),
            Audit.dui != "",
        )
        .group_by(Audit.dui, Audit.opid)
        .order_by(func.max(Audit.created).desc(), Audit.dui, Audit.opid)
        .limit(1000)
    )
    if app.config.get("NEW_AFTER") is not None:
        statement = statement.where(Audit.created >= app.config["NEW_AFTER"])
    return [
        {"dui": row["dui"], "curi": app.config["SOURCE_NS"] + row["opid"]}
        for row in _rows(statement)
        if re.fullmatch(r"M[0-9]{6,9}", row["opid"] or "")
    ]


def _month(column):
    if db.engine.dialect.name == "sqlite":
        return func.strftime("%Y-%m", column)
    if db.engine.dialect.name == "postgresql":
        return func.to_char(func.timezone("UTC", column), "YYYY-MM")
    return func.convert(literal_column("VARCHAR(7)"), column, literal_column("126"))


def getReportMonth(targetyear=None):
    created = select(_month(Audit.created).label("yr_mon")).where(
        _translation_filter(), Audit.targetyear == _year(targetyear)
    )
    resolved = select(_month(Audit.updated).label("yr_mon")).where(
        _translation_filter(),
        Audit.targetyear == _year(targetyear),
        Audit.tstate.in_(("approved", "rejected")),
    )
    months = union(created, resolved).subquery()
    return list(db.session.scalars(select(months.c.yr_mon).order_by(months.c.yr_mon)))


def getAuditEvent(targetyear=None):
    return _rows(
        select(Audit.event, func.count().label("cnt"))
        .where(_translation_filter(), Audit.targetyear == _year(targetyear))
        .group_by(Audit.event)
        .order_by(Audit.event)
    )


def getAuditStatus(targetyear=None):
    return _rows(
        select(Audit.tstate, func.count().label("cnt"))
        .where(_translation_filter(), Audit.targetyear == _year(targetyear))
        .group_by(Audit.tstate)
        .order_by(Audit.tstate)
    )


def getAuditEventStatus(event, targetyear=None):
    return _rows(
        select(Audit.event, Audit.tstate, func.count().label("cnt"))
        .where(
            _translation_filter(),
            Audit.targetyear == _year(targetyear),
            Audit.event == event,
        )
        .group_by(Audit.event, Audit.tstate)
        .order_by(Audit.tstate)
    )


def _user_counts(targetyear, event=None):
    fields = [Audit.userid, Audit.tstate]
    if event is not None:
        fields.append(Audit.event)
    statement = select(*fields, func.count().label("cnt")).where(
        _translation_filter(), Audit.targetyear == _year(targetyear)
    )
    if event is not None:
        statement = statement.where(Audit.event == event)
    return statement.group_by(*fields).subquery()


def getAuditUserStatus(userid="", tstate="", targetyear=None, route=None):
    counts = _user_counts(targetyear)
    if not str(userid) and not tstate:
        if route != "approve":
            return getAuditStatus(targetyear)
        statement = select(counts.c.userid, User.username, User.ugroup).select_from(
            counts.outerjoin(User, User.id == counts.c.userid)
        )
        return _rows(statement.distinct().order_by(User.username))
    statement = select(
        counts.c.userid, User.username, counts.c.tstate, User.ugroup, counts.c.cnt
    ).select_from(counts.outerjoin(User, User.id == counts.c.userid))
    statement = statement.where(counts.c.userid > -1)
    if str(userid):
        statement = statement.where(counts.c.userid == userid)
    if tstate:
        statement = statement.where(counts.c.tstate == tstate)
    return _rows(statement.order_by(User.username, counts.c.tstate))


def getAuditUsersEvent(event, userid="", tstate="", targetyear=None, route=None):
    if not userid and not tstate:
        return _rows(
            select(Audit.event, func.count().label("cnt"))
            .where(
                _translation_filter(),
                Audit.targetyear == _year(targetyear),
                Audit.event == event,
            )
            .group_by(Audit.event)
            .order_by(Audit.event)
        )
    counts = _user_counts(targetyear, event)
    statement = select(
        counts.c.userid,
        User.username,
        counts.c.event,
        counts.c.tstate,
        User.ugroup,
        counts.c.cnt,
    ).select_from(counts.outerjoin(User, User.id == counts.c.userid))
    if userid:
        statement = statement.where(counts.c.userid == userid)
    if tstate:
        statement = statement.where(counts.c.tstate == tstate)
    return _rows(statement.order_by(User.username, counts.c.tstate))


def getAuditForItem(dui, cui=None, targetyear=None):
    statement = _audit_select().where(Audit.dui == dui)
    if cui:
        statement = statement.where(Audit.opid == cui)
    if targetyear:
        statement = statement.where(Audit.targetyear == targetyear)
    return _rows(statement.order_by(Audit.id))


def getAuditLocked(dui):
    return _first(
        select(Audit.apid)
        .where(
            Audit.dui == dui,
            Audit.event == "lock",
            Audit.tstate == "locked",
            Audit.otype == "descriptor",
        )
        .order_by(Audit.id.desc())
        .limit(1)
    )


def getAuditRecord(apid):
    records = _rows(_audit_select().where(Audit.apid == apid).limit(2))
    if len(records) > 1:
        raise AuditConflict
    return records[0] if records else None


def getAuditPending(
    tstate="pending", userid=None, event=None, sort="asc", limit=500, targetyear=None
):
    fields = tuple(field for field in _AUDIT_FIELDS if field != "resolvedby")
    statement = _audit_select(fields).where(
        Audit.tstate == tstate, Audit.targetyear == _year(targetyear)
    )
    if userid or userid == 0:
        statement = statement.where(Audit.userid == userid)
    if event:
        statement = statement.where(Audit.event == event)
    return _rows(_ordered(statement, Audit.id, sort, limit))


def getAuditResolved(
    userid,
    tstate=None,
    event=None,
    resolvedby=None,
    sort="desc",
    targetyear=None,
    limit=500,
):
    statement = _audit_select().where(
        Audit.targetyear == _year(targetyear),
        Audit.userid == userid,
        _translation_filter(),
    )
    statement = (
        statement.where(Audit.tstate == tstate)
        if tstate
        else statement.where(Audit.tstate.in_(("approved", "rejected")))
    )
    if resolvedby:
        statement = statement.where(Audit.resolvedby == resolvedby)
    if event:
        statement = statement.where(Audit.event == event)
    return _rows(_ordered(statement, Audit.updated, sort, limit))


def getReport(view=None, targetyear=None, userid=None, mon=None):
    resolved = view == "resolved"
    month = _month(Audit.updated if resolved else Audit.created).label("yr_mon")
    owner = Audit.resolvedby if resolved else Audit.userid
    grouped = select(
        month,
        owner.label("owner"),
        Audit.event,
        Audit.tstate,
        func.count().label("cnt"),
        Audit.targetyear,
    ).where(_translation_filter(), Audit.targetyear == _year(targetyear))
    if resolved:
        grouped = grouped.where(Audit.tstate.in_(("approved", "rejected")))
    counts = grouped.group_by(
        month, owner, Audit.event, Audit.tstate, Audit.targetyear
    ).subquery()
    join_on = User.username == counts.c.owner if resolved else User.id == counts.c.owner
    user_id = User.id if resolved else counts.c.owner
    username = counts.c.owner if resolved else User.username
    statement = select(
        counts.c.yr_mon,
        user_id.label("userid"),
        username.label("username"),
        counts.c.event,
        counts.c.tstate,
        counts.c.cnt,
        counts.c.targetyear,
    ).select_from(counts.outerjoin(User, join_on))
    if userid:
        statement = statement.where(user_id == userid)
    if mon:
        statement = statement.where(counts.c.yr_mon == mon)
    return _rows(
        statement.order_by(counts.c.yr_mon, user_id, counts.c.event, counts.c.tstate)
    )


def deleteUser(userid, *, audit=None):
    return _write(
        delete(User).where(User.id == userid), existing_user=True, audit=audit
    )
