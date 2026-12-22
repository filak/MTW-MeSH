"""Convert historical local timestamps to UTC and require datetime fields."""

from alembic import context, op
import sqlalchemy as sa

from application.modules.database_migrations import (
    UTC_SERVER_DEFAULT,
    UTC_SQLITE_DEFAULT,
)

revision = "0001_utc"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    converted = context.config.attributes["converted"]
    if connection.dialect.name == "sqlite":
        _sqlite(connection, converted)
    else:
        _mssql(connection, converted)


def _sqlite(connection, converted):
    # Table recreation requires dependent views to be absent during ALTER TABLE.
    objects = connection.exec_driver_sql(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE (type IN ('view', 'trigger') OR "
        "(type='index' AND tbl_name IN ('users', 'audit'))) AND sql IS NOT NULL"
    ).fetchall()
    quote = connection.dialect.identifier_preparer.quote
    for kind, name, sql in objects:
        connection.exec_driver_sql(f"DROP {kind.upper()} {quote(name)}")
    sequences = dict(
        connection.exec_driver_sql("SELECT name, seq FROM sqlite_sequence").all()
    )
    for table, rows in converted.items():
        if rows:
            connection.execute(
                sa.text(
                    f"UPDATE {table} SET created=:created, updated=:updated WHERE id=:id"
                ),
                [
                    {
                        "id": row["id"],
                        **{
                            key: row[key]
                            .replace(tzinfo=None)
                            .isoformat(sep=" ", timespec="microseconds")
                            for key in ("created", "updated")
                        },
                    }
                    for row in rows
                ],
            )
        # Override reflection types to prevent SQLite CAST(text AS DATETIME),
        # which would turn date strings into numeric years during the copy.
        with op.batch_alter_table(
            table,
            recreate="always",
            reflect_args=[
                sa.Column(field, sa.DateTime()) for field in ("created", "updated")
            ],
            table_kwargs={"sqlite_autoincrement": True},
        ) as batch:
            for field in ("created", "updated"):
                batch.alter_column(
                    field,
                    type_=sa.DateTime(),
                    nullable=False,
                    server_default=UTC_SQLITE_DEFAULT,
                )
        if table in sequences:
            result = connection.execute(
                sa.text("UPDATE sqlite_sequence SET seq=:seq WHERE name=:name"),
                {"name": table, "seq": sequences[table]},
            )
            if not result.rowcount:
                connection.execute(
                    sa.text(
                        "INSERT INTO sqlite_sequence (name, seq) VALUES (:name, :seq)"
                    ),
                    {"name": table, "seq": sequences[table]},
                )
    for kind, name, sql in objects:
        if kind == "trigger" and name in ("users_upd_trig", "audit_upd_trig"):
            continue
        connection.exec_driver_sql(sql)
    for table in converted:
        connection.exec_driver_sql(
            f"CREATE TRIGGER {table}_upd_trig AFTER UPDATE ON {table} "
            "WHEN NEW.updated = OLD.updated BEGIN "
            f"UPDATE {table} SET updated = "
            "strftime('%Y-%m-%d %H:%M:%f','now') || '000' WHERE id = NEW.id; END"
        )


def _mssql(connection, converted):
    for table, rows in converted.items():
        for field in ("created", "updated"):
            # Remove a legacy server default before changing its column type.
            defaults = (
                connection.execute(
                    sa.text(
                        "SELECT dc.name FROM sys.default_constraints dc "
                        "JOIN sys.columns c ON c.object_id=dc.parent_object_id "
                        "AND c.column_id=dc.parent_column_id "
                        "WHERE dc.parent_object_id=OBJECT_ID(:table) AND c.name=:field"
                    ),
                    {"table": table, "field": field},
                )
                .scalars()
                .all()
            )
            for name in defaults:
                quoted = connection.dialect.identifier_preparer.quote(name)
                connection.exec_driver_sql(
                    f"ALTER TABLE {table} DROP CONSTRAINT {quoted}"
                )
            op.alter_column(
                table, field, type_=sa.DateTime(timezone=True), nullable=False
            )
            op.alter_column(table, field, server_default=UTC_SERVER_DEFAULT)
        if rows:
            statement = sa.text(
                f"UPDATE {table} SET created=:created, updated=:updated WHERE id=:id"
            ).bindparams(
                sa.bindparam("created", type_=sa.DateTime(timezone=True)),
                sa.bindparam("updated", type_=sa.DateTime(timezone=True)),
            )
            connection.execute(statement, rows)


def downgrade() -> None:
    raise RuntimeError(
        "UTC migration is irreversible. Restore the pre-migration backup."
    )
