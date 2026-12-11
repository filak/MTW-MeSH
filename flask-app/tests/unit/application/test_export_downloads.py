"""Web downloads use the same fixed instance directory as worker exports."""

import sqlite3


def test_download_uses_instance_out_and_ignores_legacy_directory(
    web_client, web_app, account, tmp_path, monkeypatch
):
    with sqlite3.connect(web_app.config["DATABASE"]) as connection:
        connection.execute("UPDATE users SET ugroup = 'manager'")
    assert web_client.post("/login/", data=account).status_code == 302
    name = "2026_training_base.csv.gz"
    (tmp_path / "_data/out" / name).write_bytes(b"current export")
    legacy = tmp_path / "obsolete"
    legacy.mkdir()
    (legacy / name).write_bytes(b"old export")
    (legacy / "old-only.csv").write_bytes(b"old only")
    monkeypatch.setitem(web_app.config, "EXP_DIR", str(legacy))
    response = web_client.get("/download/" + name)
    assert response.status_code == 200
    assert response.data == b"current export"
    assert "attachment" in response.headers["Content-Disposition"]
    assert web_client.get("/download/old-only.csv").status_code == 404
