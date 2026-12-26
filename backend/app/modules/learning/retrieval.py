"""
retrieval.py — TiDB vector retrieval for knowledge base.

Implements cosine similarity search over kb_chunks embeddings.
"""

import json
from functools import lru_cache
from typing import Any, Dict, List

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.learning.models import KBChunk, KBDocument


@lru_cache(maxsize=1)
def get_embedder():
    """Lazy load sentence transformer."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings.EMBEDDING_MODEL, device="cpu")


def embed_query(query: str) -> List[float]:
    """Embed a query string."""
    embedder = get_embedder()
    embedding = embedder.encode(query, normalize_embeddings=True)
    return embedding.tolist()


def vector_search(
    db: Session,
    query_embedding: List[float],
    top_k: int = 5,
    distance_threshold: float = 0.7,
) -> List[Dict[str, Any]]:
    """
    Rank chunks by cosine distance in TiDB. The optimizer chooses the search plan.

    Args:
        db: Database session
        query_embedding: 384-dim normalized embedding
        top_k: Number of results to return
        distance_threshold: Maximum cosine distance (0-2), lower = more similar

    Returns:
        List of dicts with chunk data and similarity score
    """
    if db.get_bind().dialect.name == "sqlite" or (
        settings.ENVIRONMENT != "production"
        and "tidb" not in db.scalar(text("SELECT VERSION()")).lower()
    ):
        return fallback_vector_search(db, query_embedding, top_k, distance_threshold)
    if len(query_embedding) != 384:
        raise ValueError("Expected a 384-dimensional embedding")
    # A WHERE clause below TopN prevents TiDB from selecting its HNSW path.
    # Retry with an exact filtered search only when legacy NULL distances
    # consume a result slot. Never send a stored vector back to the client.
    sql = """
        SELECT c.id,c.document_id,c.chunk_index,c.page,c.text,c.chunk_metadata,
               d.title AS document_title,d.source_url,d.license,d.version,c.distance
        FROM (
            SELECT id,document_id,chunk_index,page,text,chunk_metadata,
                   VEC_COSINE_DISTANCE(embedding,:vector) AS distance
            FROM kb_chunks {predicate}
            ORDER BY VEC_COSINE_DISTANCE(embedding,:vector) LIMIT :k
        ) c JOIN kb_documents d ON d.id=c.document_id
        ORDER BY c.distance
    """
    params = {"vector": json.dumps(query_embedding, allow_nan=False), "k": top_k}
    rows = db.execute(text(sql.format(predicate="")), params).mappings().all()
    if any(row["distance"] is None for row in rows):
        filtered = sql.format(predicate="WHERE VEC_COSINE_DISTANCE(embedding,:vector) IS NOT NULL")
        rows = db.execute(text(filtered), params).mappings().all()
    return [
        dict(row, metadata=row["chunk_metadata"], similarity=1.0 - float(row["distance"]))
        for row in rows
        if row["distance"] is not None and row["distance"] <= distance_threshold
    ]


def fallback_vector_search(
    db: Session,
    query_embedding: List[float],
    top_k: int = 5,
    distance_threshold: float = 0.7,
) -> List[Dict[str, Any]]:
    """Fallback: fetch all embeddings and compute cosine similarity in Python."""
    import numpy as np

    chunks = db.query(KBChunk).join(KBDocument).all()
    query_vec = np.array(query_embedding)

    results = []
    for chunk in chunks:
        try:
            chunk_embedding = (
                json.loads(chunk.embedding) if isinstance(chunk.embedding, str) else chunk.embedding
            )
            chunk_vec = np.array(chunk_embedding)

            # Cosine similarity (vectors are normalized)
            similarity = float(np.dot(query_vec, chunk_vec))
            distance = 1.0 - similarity

            if distance <= distance_threshold:
                doc = chunk.document
                results.append(
                    {
                        "id": chunk.id,
                        "document_id": chunk.document_id,
                        "chunk_index": chunk.chunk_index,
                        "page": chunk.page,
                        "text": chunk.text,
                        "metadata": chunk.chunk_metadata,
                        "embedding": chunk.embedding,
                        "document_title": doc.title if doc else "",
                        "source_url": doc.source_url if doc else "",
                        "license": doc.license if doc else "",
                        "version": doc.version if doc else "",
                        "distance": distance,
                        "similarity": similarity,
                    }
                )
        except Exception:
            continue

    # Sort by distance (ascending = most similar first)
    results.sort(key=lambda x: x["distance"])
    return results[:top_k]


def retrieve_for_question(
    db: Session,
    question: str,
    top_k: int = 5,
    distance_threshold: float = 0.7,
) -> List[Dict[str, Any]]:
    """High-level retrieval for a student question."""
    if not db.query(KBDocument.id).first():
        return []
    query_embedding = embed_query(question)
    return vector_search(db, query_embedding, top_k, distance_threshold)
