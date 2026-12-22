"""Web login and password authentication."""

import bcrypt
import hashlib
import json
from functools import wraps
from secrets import compare_digest
from flask import session, redirect, request, url_for
from flask import current_app as app


def hash_pwd(password):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def check_pwd(password, hashed_password):
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def get_auth_version(username: str, password_hash: str, role: str) -> str:
    """Fingerprint the account fields that invalidate existing sessions."""
    value = json.dumps([username, password_hash, role]).encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def session_is_current() -> bool:
    """Check account status and credentials before a protected request."""
    from application.modules import database as mdb

    if not session.get("logged_in"):
        return False
    if session.get("userid") == 0:
        username = app.config["ADMINNAME"]
        password_hash = app.config["ADMINPASS"]
        role = "admin"
    else:
        account = mdb.getUserAuthState(session.get("userid"))
        if not account:
            return False
        username = account["username"]
        password_hash = account["passwd"]
        role = account["ugroup"]
        if role not in app.config["ROLES"] or role in ("disabled", "locked"):
            return False
    return (
        session.get("logged_user") == username
        and session.get("ugroup") == role
        and compare_digest(
            session.get("auth_version", ""),
            get_auth_version(username, password_hash, role),
        )
    )


def login_required(f):
    @wraps(f)
    def secure_function(*args, **kwargs):
        if not session_is_current():
            session.clear()
            session["next"] = request.url
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return secure_function
