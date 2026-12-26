import os
from pathlib import Path

import pytest


def test_file_import_preserves_source_metadata(tmp_path, monkeypatch):
    import json
    import sys
    from unittest.mock import MagicMock

    from app.scripts import ingest_kb

    entries = [
        dict(title="Alpha", source_url="kb://alpha", license="internal", version="1", content="A"),
        dict(title="Beta", source_url="kb://beta", license="CC0", version="2", content="B"),
    ]
    path = tmp_path / "study.json"
    path.write_text(json.dumps(entries), encoding="utf8")
    monkeypatch.setattr(ingest_kb, "SessionLocal", MagicMock())
    save = MagicMock(return_value=2)
    monkeypatch.setattr(ingest_kb, "ingest_many", save)
    monkeypatch.setattr(sys, "argv", ["ingest_kb", "--file", str(path)])
    ingest_kb.main()
    assert save.call_args.args[1] == entries
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--version", "3"])
    ingest_kb.main()
    assert save.call_args.args[1] == [dict(entry, version="3") for entry in entries]


def test_batched_ingestion_replaces_only_missing_or_changed_sources(db_session, monkeypatch):
    import numpy as np

    from app.modules.learning.models import KBChunk, KBDocument
    from app.scripts import ingest_kb

    calls = []

    class Encoder:
        def encode(self, texts, normalize_embeddings):
            calls.append(texts)
            return np.ones((len(texts), 384))

    monkeypatch.setattr(ingest_kb, "get_embedder", Encoder)
    docs = [
        dict(title=key, content=key, source_url=f"kb://{key}", license="internal", version="1")
        for key in ("alpha", "beta", "gamma")
    ]
    assert ingest_kb.ingest_many(db_session, docs) == 3
    ids = {d.title: d.id for d in db_session.query(KBDocument)}
    assert ingest_kb.ingest_many(db_session, docs) == 0
    db_session.query(KBChunk).filter_by(document_id=ids["beta"]).delete()
    docs[2].update(content="new gamma", version="2")
    assert ingest_kb.ingest_many(db_session, docs) == 2
    assert calls == [["alpha", "beta", "gamma"], ["beta", "new gamma"]]
    assert {d.title: d.id for d in db_session.query(KBDocument)} == ids
    assert db_session.query(KBChunk).count() == 3
    with pytest.raises(ValueError, match="Duplicate"):
        ingest_kb.ingest_many(db_session, docs + docs)


@pytest.mark.skipif(os.getenv("TEST_EMBEDDINGS") != "1", reason="requires cached MiniLM model")
def test_local_embeddings(db_session):
    from app.modules.learning.eval_questions import EVAL_QUESTIONS
    from app.modules.learning.models import KBChunk
    from app.modules.learning.retrieval import retrieve_for_question
    from app.scripts.ingest_kb import ingest_many, load_documents

    docs = list(load_documents(Path("knowledge_base")))
    assert docs and ingest_many(db_session, docs) == len(docs)
    assert ingest_many(db_session, docs) == 0
    assert db_session.query(KBChunk).count() == len(docs)
    known = [q for q in EVAL_QUESTIONS if q.expected_route == "knowledge_base" and q.expected_sources]
    hits = 0
    for q in known:
        results = retrieve_for_question(db_session, q.question, distance_threshold=0.55)
        urls = [row["source_url"] for row in results]
        hits += q.expected_sources[0]["url"] in urls
        print(q.id, urls)
    print("Recall at 5:", hits, len(known))
    assert hits >= 0.875 * len(known)
