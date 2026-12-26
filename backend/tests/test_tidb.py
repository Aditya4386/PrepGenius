"""Opt-in transaction against a migrated TiDB database. Only a random fixture is written."""

import json
import os
import ssl
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.modules.learning.models import KBChunk, KBDocument
from app.modules.learning.retrieval import vector_search


@pytest.mark.skipif(not os.getenv("TEST_TIDB_URL"), reason="no explicit TiDB test URL")
def test_tidb_vector_round_trip():
    engine = create_engine(
        os.environ["TEST_TIDB_URL"],
        connect_args={"ssl": ssl.create_default_context(cafile=os.getenv("TEST_TIDB_CA") or None)},
        hide_parameters=True,
    )
    try:
        with Session(engine) as db:
            assert "tidb" in db.scalar(text("SELECT VERSION()")).lower()
            schema = db.execute(text("SHOW CREATE TABLE kb_chunks")).one()[1].upper()
            assert "VECTOR(384)" in schema and "IDX_KB_EMBEDDING" in schema
            key = uuid4().hex
            doc = KBDocument(
                title="Integration fixture", content_hash=key, source_url=f"kb://fixture/{key}"
            )
            vector = [1.0] + [0.0] * 383
            doc.chunks.append(KBChunk(chunk_index=1, text="No embedding", embedding=None))
            doc.chunks.append(KBChunk(chunk_index=0, text="Fixture", embedding=json.dumps(vector)))
            db.add(doc)
            db.flush()
            document_id = doc.id
            rows = vector_search(db, vector, top_k=1, distance_threshold=0.001)
            assert any(row["document_id"] == document_id for row in rows)
            db.rollback()
        with Session(engine) as readback:
            assert readback.get(KBDocument, document_id) is None
            assert not readback.query(KBChunk.id).filter_by(document_id=document_id).first()
    finally:
        engine.dispose()
