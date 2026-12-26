"""Read-only check of the deployed TiDB schema, stored vectors and reference retrieval."""

import json
import sys

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core.config import settings
from app.db.base import Base
from app.db.session import SessionLocal, register_models
from app.modules.learning.eval_questions import get_questions_by_route
from app.modules.learning.retrieval import get_embedder, vector_search


def check_storage(db):
    if (
        db.get_bind().dialect.name != "mysql"
        or "tidb" not in db.scalar(text("SELECT VERSION()")).lower()
    ):
        raise ValueError("Expected TiDB")
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    if db.scalar(text("SELECT version_num FROM alembic_version")) != head:
        raise ValueError("Database migration is behind the application")
    columns = set(
        db.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema=DATABASE()"
            )
        )
    )
    missing = [
        f"{table.name}.{col.name}"
        for table in Base.metadata.sorted_tables
        for col in table.columns
        if (table.name, col.name) not in columns
    ]
    if missing:
        raise ValueError(f"Missing application columns: {missing}")
    ddl = db.execute(text("SHOW CREATE TABLE kb_chunks")).one()[1].lower()
    if "vector(384)" not in ddl or "idx_kb_embedding" not in ddl:
        raise ValueError("Missing vector column or index")
    counts = db.execute(
        text("""
            SELECT COUNT(DISTINCT d.id) AS documents, COUNT(DISTINCT d.source_url) AS sources,
                   COUNT(c.id) AS chunks, COUNT(c.embedding) AS vectors,
                   COUNT(DISTINCT c.document_id) AS covered
            FROM kb_documents d LEFT JOIN kb_chunks c ON d.id=c.document_id
        """)
    ).one()
    if (
        not counts.documents
        or counts.documents != counts.sources
        or counts.documents != counts.covered
        or counts.vectors != counts.chunks
    ):
        raise ValueError("Empty, duplicated or incomplete knowledge base")
    return {
        "migration": head,
        "application_tables": len(Base.metadata.tables),
        "documents": counts.documents,
        "vectors": counts.vectors,
        "dimensions": 384,
        "index_defined": True,
    }


def check_search(db):
    samples = get_questions_by_route("knowledge_base")
    vectors = get_embedder().encode([q.question for q in samples], normalize_embeddings=True)
    results = {"top_one": 0, "top_k": 0, "questions": 0, "no_matches": 0, "negative_controls": 0}
    misses = []
    for q, v in zip(samples, vectors, strict=True):
        rows = vector_search(db, v.tolist(), settings.KB_TOP_K, settings.KB_DISTANCE_THRESHOLD)
        if q.expects_insufficient_evidence:
            results["negative_controls"] += 1
            results["no_matches"] += int(not rows)
        elif q.expected_sources:
            expected = {s["url"] for s in q.expected_sources}
            results["questions"] += 1
            results["top_one"] += int(bool(rows) and rows[0]["source_url"] in expected)
            if expected.intersection(row["source_url"] for row in rows):
                results["top_k"] += 1
            else:
                misses.append(q.id)
    return {**results, "k": settings.KB_TOP_K, "misses": misses}


def main():
    register_models()
    try:
        with SessionLocal() as db:
            storage = check_storage(db)
            db.rollback()  # Release the connection before loading the CPU model.
            results = check_search(db)
            print(json.dumps({"storage": storage, "retrieval": results}, indent=2))
            return int(bool(results["misses"]) or results["no_matches"] != results["negative_controls"])
    except ValueError as exc:
        print(f"Verification failed: {exc}", file=sys.stderr)
    except Exception as exc:
        print(
            f"Verification failed ({type(exc).__name__}). Check TLS, database and model settings.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
