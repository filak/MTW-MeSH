"""Preserve fallback behavior while allowing process interruption."""

import pytest
from itsdangerous import BadData

from shared import auth, utils


@pytest.mark.parametrize(
    "error", [BadData("invalid token"), RuntimeError("bug"), KeyboardInterrupt()]
)
def test_token_decode_failure_scope(monkeypatch, error):
    def loads(*args, **kwargs):
        raise error

    monkeypatch.setattr(auth.URLSafeTimedSerializer, "loads", loads)
    if isinstance(error, Exception):
        assert auth.decodeApiToken("token", "test-secret") is False
    else:
        with pytest.raises(type(error)):
            auth.decodeApiToken("token", "test-secret")


def test_json_invalid_data_uses_default(tmp_path):
    source = tmp_path / "invalid.json"
    source.write_bytes(b"\xff")
    assert utils.loadJsonFile(source, default={}) == {}
    source.write_text("{", encoding="utf-8")
    assert utils.loadJsonFile(source, default={}) == {}
    assert utils.loadJsonFile(tmp_path / "missing.json", default={}) == {}


def test_json_loader_preserves_fallback(tmp_path, monkeypatch):
    source = tmp_path / "valid.json"
    source.write_text("{}", encoding="utf-8")

    def load(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(utils.json, "load", load)
    assert utils.loadJsonFile(source, default={}) == {}
