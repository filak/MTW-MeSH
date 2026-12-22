"""Future Alembic revisions use the existing explicit migration service."""

import sqlite3

from alembic.config import Config
from sqlalchemy import create_engine

from application.modules import database_migrations as migrations


def test_future_revision_dry_run_upgrade_and_backup(tmp_path, monkeypatch):
    scripts = tmp_path / "migrations"
    versions = scripts / "versions"
    versions.mkdir(parents=True)
    (scripts / "env.py").write_text(
        "from alembic import context\nconnection = context.config.attributes['connection']\ncontext.configure(connection=connection, transactional_ddl=True)\nwith context.begin_transaction(): context.run_migrations()\n",
        encoding="utf-8",
    )
    (versions / "0001.py").write_text(
        "revision='0001_utc'\ndown_revision=None\ndef upgrade(): pass\n",
        encoding="utf-8",
    )
    (versions / "0002.py").write_text(
        "from alembic import op\nrevision='0002_future'\ndown_revision='0001_utc'\ndef upgrade(): op.execute('CREATE TABLE future_feature (value INTEGER)')\n",
        encoding="utf-8",
    )

    def config(connection, **attributes):
        result = Config()
        result.set_main_option("script_location", str(scripts))
        result.attributes.update(connection=connection, **attributes)
        return result

    monkeypatch.setattr(migrations, "alembic_config", config)
    path = tmp_path / "management.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE alembic_version(version_num TEXT); INSERT INTO alembic_version VALUES ('0001_utc'); CREATE TABLE retained(id INTEGER); INSERT INTO retained VALUES(73);"
    )
    connection.close()
    engine = create_engine("sqlite:///" + str(path))
    try:
        before = path.read_bytes()
        assert migrations.upgrade_database(engine, check=True) == {"revisions": 1}
        assert path.read_bytes() == before
        assert not list(tmp_path.glob("*.bak"))
        assert migrations.upgrade_database(engine) == {"revisions": 1}
        with engine.connect() as connection:
            assert migrations.current_revision(connection) == "0002_future"
            assert (
                connection.exec_driver_sql("SELECT id FROM retained").scalar_one() == 73
            )
        assert len(list(tmp_path.glob("*.bak"))) == 1
        assert migrations.upgrade_database(engine) == {}
    finally:
        engine.dispose()
