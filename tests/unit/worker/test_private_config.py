"""Worker authentication loads optional private INI settings without a database."""

import base64

from shared.auth import genApiToken
from shared.database_config import load_private_settings


def test_worker_uses_private_basic_credentials(worker_factory, monkeypatch, tmp_path):
    import worker

    path = tmp_path / "conf/cred/mtw.secrets.ini"
    path.parent.mkdir(parents=True)
    path.write_text(
        "[worker]\nAPI_AUTH_BASIC_USER=test-user\nAPI_AUTH_BASIC_PWD=literal%pwd\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "shared.database_config.get_instance_dir",
        lambda app, name: str(tmp_path / name),
    )
    monkeypatch.setattr(worker, "load_private_settings", load_private_settings)
    app = worker_factory()
    assert app.config["API_AUTH_BASIC"] == ("test-user", "literal%pwd")
    assert "MSSQL_PWD" not in app.config
    client = app.test_client()
    token = genApiToken("test-key", salt="test-worker", data="localhost")
    headers = {"x-test-token": token}
    assert client.get("/test", headers=headers).status_code == 403
    credentials = base64.b64encode(b"test-user:literal%pwd").decode("ascii")
    headers["Authorization"] = "Basic " + credentials
    assert client.get("/test", headers=headers).status_code == 200
    assert (
        client.get(
            "/test", headers={"Authorization": headers["Authorization"]}
        ).status_code
        == 403
    )
