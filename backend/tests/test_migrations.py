from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import settings
from app.db.base import Base


def test_resume_after_interrupted_schema_upgrade(tmp_path, monkeypatch):
    """TiDB can keep DDL even when the last upgrade was not stamped."""
    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'interrupted.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num='b615a76c9e20'"))
        connection.execute(text("DROP TABLE score_snapshots"))
        connection.execute(
            text("""
            INSERT INTO kb_documents (id,title,content_hash,indexed_at)
            VALUES ('doc','Retain me','digest','2026-01-01 00:00:00')
        """)
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT title FROM kb_documents")) == "Retain me"
        assert inspect(connection).has_table("score_snapshots")
    engine.dispose()


def test_tidb_columnar_index_retry(monkeypatch):
    from importlib import import_module
    from unittest.mock import MagicMock

    import pytest
    from sqlalchemy.exc import OperationalError

    migration = import_module("migrations.versions.c2501240ab82_student_workflows")
    bind = MagicMock()
    bind.execute.return_value.one.return_value = ("kb_chunks", "embedding vector(384)")
    execute = MagicMock()
    monkeypatch.setattr(migration.op, "execute", execute)
    execute.side_effect = [
        OperationalError("index", {}, Exception(8200, "use ADD_COLUMNAR_REPLICA_ON_DEMAND")),
        None,
    ]
    migration.ensure_vector_index(bind)
    assert "ADD_COLUMNAR_REPLICA_ON_DEMAND" in execute.call_args.args[0]
    execute.side_effect = OperationalError("index", {}, Exception(8200, "different problem"))
    with pytest.raises(OperationalError):
        migration.ensure_vector_index(bind)
    bind.execute.return_value.one.return_value = ("kb_chunks", "VECTOR INDEX `idx_kb_embedding`")
    execute.reset_mock()
    migration.ensure_vector_index(bind)
    execute.assert_not_called()


def test_upgrade_twice_and_downgrade(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'empty.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    engine = create_engine(url)
    inspector = inspect(engine)
    for name, table in Base.metadata.tables.items():
        assert {col.name for col in table.columns} == {c["name"] for c in inspector.get_columns(name)}, (
            name
        )
    engine.dispose()
    command.downgrade(config, "base")


def test_upgrade_preserves_pre_profile_interviews(tmp_path, monkeypatch):
    import json

    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'prior.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "b615a76c9e20")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text("""
        INSERT INTO interview_sessions (id,student_id,created_at,version,setup,turns,summary)
        VALUES ('session','existing','2025-06-01 12:00:00',1,'{}',:turns,:summary)
        """),
            dict(
                turns=json.dumps([{"turn_index": 1}, {"turn_index": 2, "follow_up": 1}]),
                summary=json.dumps({"overall_score": 74}),
            ),
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT id FROM students")) == "existing"
        assert connection.scalar(text("SELECT COUNT(*) FROM interview_turns")) == 2
        assert (
            connection.scalar(
                text("SELECT COUNT(*) FROM interview_turns WHERE parent_turn_id IS NOT NULL")
            )
            == 1
        )
        assert connection.scalar(text("SELECT ended_at FROM interview_sessions"))
    engine.dispose()
