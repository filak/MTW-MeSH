"""Serialize CacheLib I/O and discard late saves after logout or expiry."""

from copy import deepcopy
from pathlib import Path
from flask_session.cachelib import CacheLibSessionInterface
from mtw.locking import serialized


class LocalSessions(CacheLibSessionInterface):
    def __init__(self, app):
        directory = Path(app.config["SESSION_FILE_DIR"]).resolve()
        self.mutex = directory.with_name("." + directory.name + ".lock")
        config = app.config
        super().__init__(
            app,
            client=config["SESSION_CACHELIB"],
            key_prefix=config["SESSION_KEY_PREFIX"],
            use_signer=config["SESSION_USE_SIGNER"],
            permanent=config["SESSION_PERMANENT"],
            sid_length=config.get("SESSION_ID_LENGTH", 32),
            serialization_format=config.get("SESSION_SERIALIZATION_FORMAT", "msgpack"),
        )

    def open_session(self, app, request):
        with serialized(self.mutex):
            session = super().open_session(app, request)
            session.original = deepcopy(dict(session))
            return session

    def regenerate(self, session) -> None:
        with serialized(self.mutex):
            super().regenerate(session)
            session.original = {}

    def save_session(self, app, session, response) -> None:
        if not self.should_set_storage(app, session) and session:
            return super().save_session(app, session, response)
        with serialized(self.mutex):
            before = session.original
            if before.get("logged_in") and session.get("logged_in"):
                current = self._retrieve_session_data(self._get_store_id(session.sid))
                if (
                    not current
                    or not current.get("logged_in")
                    or any(
                        current.get(key) != before.get(key)
                        for key in ("userid", "auth_version")
                    )
                ):
                    return
                # Preserve other requests' changes to unrelated top-level fields.
                for key in before.keys() | current.keys():
                    if (
                        (key in session) == (key in before)
                        and session.get(key) == before.get(key)
                        and (
                            (key in current) != (key in before)
                            or current.get(key) != before.get(key)
                        )
                    ):
                        if key in current:
                            session[key] = current[key]
                        else:
                            session.pop(key, None)
            super().save_session(app, session, response)
