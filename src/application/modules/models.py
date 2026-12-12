"""Web database models with timezone-aware UTC timestamps."""

from datetime import datetime
from sqlalchemy.orm import Mapped, mapped_column
from application.modules.extensions import db
from application.modules.utc_datetime import UTCDateTime, utc_default, utcnow

# Use NVARCHAR(max), rather than the legacy SQL Server NTEXT type.
_TEXT = db.UnicodeText().with_variant(db.Unicode(), "mssql")


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.Index(
            "i_users_username",
            "username",
            unique=True,
            mssql_where=db.text("username IS NOT NULL"),
        ),
        {"sqlite_autoincrement": True},
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.Unicode(255))
    passwd = db.Column(_TEXT, nullable=False)
    firstname = db.Column(_TEXT)
    lastname = db.Column(_TEXT)
    ugroup = db.Column(db.Unicode(32))
    email = db.Column(_TEXT)
    phone = db.Column(_TEXT)
    theme = db.Column(_TEXT)
    created: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=utc_default(), nullable=False
    )
    updated: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utcnow,
        onupdate=utcnow,
        server_default=utc_default(),
        nullable=False,
    )
    params = db.Column(_TEXT)


class Audit(db.Model):
    __tablename__ = "audit"
    __table_args__ = {"sqlite_autoincrement": True}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    userid = db.Column(db.Integer, nullable=False)
    username = db.Column(db.Unicode(255), nullable=False)
    targetyear = db.Column(db.Integer, nullable=False)
    event = db.Column(db.Unicode(100), nullable=False)
    otype = db.Column(db.Unicode(32), nullable=False)
    label = db.Column(_TEXT)
    detail = db.Column(_TEXT)
    opid = db.Column(_TEXT)
    dui = db.Column(db.Unicode(255))
    tstate = db.Column(db.Unicode(32))
    resolvedby = db.Column(db.Unicode(255))
    note = db.Column(_TEXT)
    apid = db.Column(db.Unicode(36))
    created: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=utc_default(), nullable=False
    )
    updated: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utcnow,
        onupdate=utcnow,
        server_default=utc_default(),
        nullable=False,
    )
    params = db.Column(_TEXT)
