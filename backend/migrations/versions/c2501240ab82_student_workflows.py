"""Durable workflow state, learning evidence, interview turns and dashboard."""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "c2501240ab82"
down_revision = "b615a76c9e20"
branch_labels = None
depends_on = None


class Vector(sa.types.UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return "VECTOR(384)"


def ensure_vector_index(bind):
    ddl = bind.execute(sa.text("SHOW CREATE TABLE kb_chunks")).one()[1].lower()
    if "idx_kb_embedding" in ddl:
        return
    definition = "idx_kb_embedding ((VEC_COSINE_DISTANCE(embedding))) USING HNSW"
    try:
        op.execute(
            "CREATE VECTOR INDEX idx_kb_embedding ON kb_chunks "
            "((VEC_COSINE_DISTANCE(embedding))) USING HNSW"
        )
    except sa.exc.OperationalError as exc:
        # Cloud Starter requires explicit consent to provision a columnar replica.
        if exc.orig.args[0] != 8200 or "ADD_COLUMNAR_REPLICA_ON_DEMAND" not in str(exc.orig):
            raise
        op.execute(f"ALTER TABLE kb_chunks ADD VECTOR INDEX {definition} ADD_COLUMNAR_REPLICA_ON_DEMAND")


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    mysql = bind.dialect.name == "mysql"
    tidb = mysql and "tidb" in bind.scalar(sa.text("SELECT VERSION()")).lower()
    timestamp = DATETIME(fsp=6) if mysql else sa.DateTime()

    # TiDB commits each DDL statement, even if a later statement fails. Resume
    # a partially completed upgrade without recreating tables or losing rows.
    def create_table(name, *columns):
        if not inspector.has_table(name):
            op.create_table(name, *columns)

    def create_index(name, table, columns):
        if tidb:
            # MySQL reflection cannot parse TiDB's fixed-size VECTOR(384).
            exists = bind.scalar(
                sa.text(
                    "SELECT 1 FROM information_schema.statistics "
                    "WHERE table_schema=DATABASE() AND table_name=:tbl AND index_name=:idx LIMIT 1"
                ),
                {"tbl": table, "idx": name},
            )
        else:
            exists = any(idx["name"] == name for idx in inspector.get_indexes(table))
        if not exists:
            op.create_index(name, table, columns)

    def add(table, *columns):
        present = {c["name"] for c in inspector.get_columns(table)}
        for col in columns:
            if col.name not in present:
                op.add_column(table, col)

    def identity():
        return sa.Column("id", sa.String(36), primary_key=True)

    def student():
        return sa.Column(
            "student_id",
            sa.String(255),
            sa.ForeignKey("students.id", ondelete="CASCADE"),
            nullable=False,
        )

    def created():
        return sa.Column("created_at", timestamp, nullable=False)

    def provenance():
        return (sa.Column("model", sa.String(100)), sa.Column("prompt_version", sa.String(50)))

    add(
        "resume_builder_sessions",
        sa.Column("progress", sa.JSON()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    add("interview_sessions", sa.Column("ended_at", timestamp), *provenance())
    # Earlier interview starts did not provision a student. Keep their transcripts accessible.
    bind.execute(
        sa.text("""
        INSERT INTO students (id,is_active,created_at,updated_at)
        SELECT i.student_id,1,MIN(i.created_at),MIN(i.created_at)
        FROM interview_sessions i LEFT JOIN students s ON s.id=i.student_id
        WHERE s.id IS NULL GROUP BY i.student_id
    """)
    )
    if not inspector.get_foreign_keys("interview_sessions"):
        with op.batch_alter_table("interview_sessions") as batch:
            batch.create_foreign_key(
                "fk_interview_student", "students", ["student_id"], ["id"], ondelete="CASCADE"
            )
    create_index("ix_interview_sessions_ended_at", "interview_sessions", ["ended_at"])
    create_index("ix_task_roadmap_status", "roadmap_tasks", ["roadmap_id", "status"])
    create_table(
        "interview_turns",
        identity(),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("interview_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_index", sa.Integer(), nullable=False),
        sa.Column("parent_turn_id", sa.String(36)),
        sa.Column("payload", sa.JSON(), nullable=False),
        created(),
        sa.UniqueConstraint("session_id", "turn_index", name="uq_interview_turn"),
    )
    sessions = sa.table(
        "interview_sessions",
        sa.column("id"),
        sa.column("turns", sa.JSON()),
        sa.column("summary", sa.JSON()),
        sa.column("created_at", sa.DateTime()),
        sa.column("ended_at", sa.DateTime()),
    )
    turns = sa.table(
        "interview_turns",
        sa.column("id"),
        sa.column("session_id"),
        sa.column("parent_turn_id"),
        sa.column("turn_index"),
        sa.column("payload", sa.JSON()),
        sa.column("created_at", sa.DateTime()),
    )
    existing_turns = {
        (row.session_id, row.turn_index): row.id
        for row in bind.execute(sa.select(turns.c.session_id, turns.c.turn_index, turns.c.id))
    }
    for row in bind.execute(sa.select(sessions)).mappings():
        parent = None
        for turn in row["turns"] or []:
            existing = existing_turns.get((row["id"], turn["turn_index"]))
            if existing:
                parent = existing
                continue
            key = str(uuid4())
            bind.execute(
                turns.insert().values(
                    id=key,
                    session_id=row["id"],
                    turn_index=turn["turn_index"],
                    parent_turn_id=parent if turn.get("follow_up") else None,
                    payload=turn,
                    created_at=row["created_at"],
                )
            )
            parent = key
        if row["summary"] and not row["ended_at"]:
            bind.execute(
                sessions.update().where(sessions.c.id == row["id"]).values(ended_at=row["created_at"])
            )
    if not inspector.has_table("kb_documents"):
        op.create_table(
            "kb_documents",
            identity(),
            sa.Column("title", sa.String(500), nullable=False),
            sa.Column("source_url", sa.String(1000)),
            sa.Column("license", sa.String(100)),
            sa.Column("version", sa.String(50)),
            sa.Column("content_hash", sa.String(64), nullable=False, index=True),
            sa.Column("indexed_at", timestamp, nullable=False),
        )
    if not inspector.has_table("kb_chunks"):
        op.create_table(
            "kb_chunks",
            identity(),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
                nullable=False,
                index=True,
            ),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("page", sa.Integer()),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("chunk_metadata", sa.JSON()),
            sa.Column("embedding", Vector() if tidb else sa.Text()),
        )
    elif tidb:
        kind = bind.scalar(
            sa.text(
                "SELECT DATA_TYPE FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='kb_chunks' AND column_name='embedding'"
            )
        )
        if kind.lower() != "vector":
            op.execute("ALTER TABLE kb_chunks ADD COLUMN new_vector VECTOR(384)")
            op.execute(
                "UPDATE kb_chunks SET new_vector=VEC_FROM_TEXT(embedding) WHERE embedding IS NOT NULL"
            )
            op.execute("ALTER TABLE kb_chunks RENAME COLUMN embedding TO legacy_embedding")
            op.execute("ALTER TABLE kb_chunks RENAME COLUMN new_vector TO embedding")
    create_index("ix_kb_chunk_document_index", "kb_chunks", ["document_id", "chunk_index"])
    if tidb:
        ensure_vector_index(bind)
    if not inspector.has_table("learning_queries"):
        op.create_table(
            "learning_queries",
            identity(),
            student(),
            sa.Column("question", sa.Text(), nullable=False),
            sa.Column("route", sa.String(20), nullable=False),
            sa.Column("grounding", sa.String(20), nullable=False),
            sa.Column("verified", sa.String(10), nullable=False),
            sa.Column("answer", sa.Text(), nullable=False),
            sa.Column("citations", sa.JSON()),
            created(),
        )
    create_index("ix_learning_query_student_created", "learning_queries", ["student_id", "created_at"])
    create_index("ix_learning_queries_student_id", "learning_queries", ["student_id"])
    add(
        "learning_queries",
        sa.Column("insufficient_evidence", sa.Boolean(), nullable=False, server_default="0"),
        *provenance(),
    )
    create_table(
        "activity_logs",
        identity(),
        student(),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("ref_id", sa.String(36), nullable=False),
        created(),
    )
    create_index("ix_activity_student_created", "activity_logs", ["student_id", "created_at"])
    create_table(
        "score_snapshots",
        identity(),
        student(),
        sa.Column("learning_completion", sa.Float()),
        sa.Column("resume_score", sa.Float()),
        sa.Column("interview_score", sa.Float()),
        sa.Column("readiness", sa.Float()),
        sa.Column("components_included", sa.Integer(), nullable=False),
        created(),
    )
    create_index("ix_snapshot_student_created", "score_snapshots", ["student_id", "created_at"])
    if mysql:
        for table in [
            "resume_analyses",
            "roadmap_adaptations",
            "interview_sessions",
            "resume_builder_sessions",
        ]:
            op.alter_column(
                table,
                "created_at",
                type_=timestamp,
                existing_type=sa.DateTime(),
                existing_nullable=False,
            )


def downgrade():
    for table in (
        "score_snapshots",
        "activity_logs",
        "interview_turns",
        "learning_queries",
        "kb_chunks",
        "kb_documents",
    ):
        op.drop_table(table)
    if any(
        fk["name"] == "fk_interview_student"
        for fk in sa.inspect(op.get_bind()).get_foreign_keys("interview_sessions")
    ):
        with op.batch_alter_table("interview_sessions") as batch:
            batch.drop_constraint("fk_interview_student", type_="foreignkey")
    op.drop_index("ix_task_roadmap_status", table_name="roadmap_tasks")
    op.drop_index("ix_interview_sessions_ended_at", table_name="interview_sessions")
    for table, cols in [
        ("resume_builder_sessions", ("progress", "version")),
        ("interview_sessions", ("ended_at", "model", "prompt_version")),
    ]:
        for col in cols:
            op.drop_column(table, col)
