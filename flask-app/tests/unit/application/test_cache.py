"""Exercise the custom backend through Flask-Caching without external services."""

import pytest
from flask import Flask
from flask_caching import Cache

from application.custom.flask_caching.contrib.filesystemcachemsgspec import (
    FileSystemCacheMsgspec,
)


@pytest.mark.parametrize("compress", [False, True])
def test_backend_loading_and_storage(tmp_path, compress) -> None:
    app = Flask(__name__)
    app.config.update(
        CACHE_TYPE=(
            "application.custom.flask_caching.contrib."
            "filesystemcachemsgspec.FileSystemCacheMsgspec"
        ),
        CACHE_DIR=str(tmp_path),
        CACHE_THRESHOLD=1000,
        CACHE_COMPRESS=compress,
    )
    cache = Cache(app)
    with app.app_context():
        assert isinstance(cache.cache, FileSystemCacheMsgspec)
        value = {"bindings": [{"label": "Příliš", "count": 2}], "hits": [1, 2]}
        assert cache.set("record", value)
        assert cache.get("record") == value
        assert cache.has("record")
        assert not cache.add("record", "replacement")
        assert cache.set("record", "updated")
        assert cache.get("record") == "updated"
        assert cache.set("expired", "old", timeout=-1)
        assert cache.get("expired") is None
        assert cache.set("permanent", "saved", timeout=0)
        assert cache.delete("record")
        assert cache.clear()
        assert cache.get("permanent") is None
        assert cache.cache._file_count == 0
        assert cache.cache._list_dir() == []


def test_file_count_survives_restart(tmp_path) -> None:
    cache = FileSystemCacheMsgspec(str(tmp_path))
    assert cache.set("first", {"value": 1})
    assert cache.set("second", "text")
    restarted = FileSystemCacheMsgspec(str(tmp_path))
    assert restarted._file_count == 2
    assert restarted.get("first") == {"value": 1}
    assert restarted.clear()
    assert restarted._list_dir() == []
