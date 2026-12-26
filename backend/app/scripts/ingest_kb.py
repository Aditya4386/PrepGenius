"""Ingest approved, versioned notes from the CLI. No HTTP upload path."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func

from app.core.config import settings
from app.db.session import SessionLocal, register_models
from app.modules.learning.models import KBChunk, KBDocument
from app.modules.learning.retrieval import get_embedder


def load_documents(source_dir: Path, single=None):
    for path in [single] if single else sorted(source_dir.rglob("*")):
        if path.suffix.lower() not in (".md", ".txt", ".pdf", ".json") or not path.is_file():
            continue
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf8"))
            for entry in data if isinstance(data, list) else [data]:
                if not all(
                    entry.get(k) for k in ("title", "source_url", "license", "version", "content")
                ):
                    raise ValueError(f"Incomplete source metadata: {path.name}")
                yield entry
            continue
        if path.suffix.lower() == ".pdf":
            import pymupdf

            with pymupdf.open(path) as doc:
                pages = [page.get_text() for page in doc]
        else:
            pages = [path.read_text(encoding="utf8")]
        yield dict(
            title=path.stem,
            source_url="kb://" + path.relative_to(source_dir).as_posix(),
            license="internal",
            version="1",
            content="\n".join(pages),
            pages=pages if path.suffix.lower() == ".pdf" else None,
        )


def chunk_document(text, chunk_size=900, overlap=150):
    if not 0 <= overlap < chunk_size:
        raise ValueError("Require 0 <= overlap < chunk size")
    text = " ".join(text.split())
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + overlap + 1, end)
            if boundary > start:
                end = boundary
        chunks.append(
            dict(
                chunk_index=len(chunks),
                text=text[start:end],
                page=None,
                metadata={"chunk_size": end - start},
            )
        )
        if end == len(text):
            break
        start = end - overlap
    return chunks


def ingest(db, data, chunk_size=900, overlap=150):
    return bool(ingest_many(db, [data], chunk_size, overlap))


def document_chunks(data, chunk_size, overlap):
    chunks = []
    for number, page in enumerate(data.get("pages") or [data["content"]], 1):
        for part in chunk_document(page, chunk_size, overlap):
            chunks.append(
                {**part, "chunk_index": len(chunks), "page": number if data.get("pages") else None}
            )
    if not chunks:
        raise ValueError("Document contains no text")
    return chunks


def ingest_many(db, documents, chunk_size=900, overlap=150):
    """Read versions together and encode only changed or incomplete documents."""
    by_url = {doc["source_url"]: doc for doc in documents}
    if len(by_url) != len(documents):
        raise ValueError("Duplicate knowledge source URL")
    if any(not url.startswith(("kb://", "https://", "http://")) for url in by_url):
        raise ValueError("Invalid knowledge source URL")
    docs = db.query(KBDocument).filter(KBDocument.source_url.in_(list(by_url))).all()
    existing = {doc.source_url: doc for doc in docs}
    if len(existing) != len(docs):
        raise ValueError("Multiple stored documents share a source URL")
    counts = dict(
        db.query(KBChunk.document_id, func.count(KBChunk.embedding))
        .filter(KBChunk.document_id.in_([doc.id for doc in docs]))
        .group_by(KBChunk.document_id)
        .all()
    )
    changes = []
    for url, data in by_url.items():
        digest = hashlib.sha256(
            json.dumps([data, chunk_size, overlap, settings.EMBEDDING_MODEL], sort_keys=True).encode()
        ).hexdigest()
        doc = existing.get(url)
        chunks = document_chunks(data, chunk_size, overlap)
        if doc and doc.content_hash == digest and counts.get(doc.id) == len(chunks):
            continue
        changes.append((doc or KBDocument(source_url=url), data, digest, chunks))
    if not changes:
        return 0
    text = [chunk["text"] for _, _, _, chunks in changes for chunk in chunks]
    vectors = get_embedder().encode(text, normalize_embeddings=True)
    if len(vectors) != len(text) or any(len(v) != 384 for v in vectors):
        raise ValueError("Each chunk must have one 384-dimensional embedding")
    replaced = [doc.id for doc, *_ in changes if doc.id]
    if replaced:
        db.query(KBChunk).filter(KBChunk.document_id.in_(replaced)).delete(synchronize_session=False)
    for doc, data, digest, _ in changes:
        doc.content_hash = digest
        doc.indexed_at = datetime.now(timezone.utc)
        doc.title = data["title"]
        doc.version = data["version"]
        doc.license = data["license"]
        db.add(doc)
    db.flush()
    parts = ((doc.id, chunk) for doc, _, _, chunks in changes for chunk in chunks)
    for (document_id, chunk), vector in zip(parts, vectors, strict=True):
        db.add(
            KBChunk(
                document_id=document_id,
                chunk_index=chunk["chunk_index"],
                page=chunk["page"],
                text=chunk["text"],
                chunk_metadata=chunk["metadata"],
                embedding=json.dumps(vector.tolist(), allow_nan=False),
            )
        )
    db.flush()
    return len(changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir", type=Path, default=Path(__file__).resolve().parents[2] / "knowledge_base"
    )
    parser.add_argument("--file", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--url")
    parser.add_argument("--license")
    parser.add_argument("--version")
    parser.add_argument("--chunk-size", type=int, default=900)
    parser.add_argument("--overlap", type=int, default=150)
    args = parser.parse_args()
    register_models()
    if args.file:
        if not args.file.is_file():
            parser.error("Missing input file")
        docs = list(load_documents(args.file.parent, single=args.file))
        if len(docs) > 1 and args.url:
            parser.error("--url can only override a single document")
        for doc in docs:
            doc.update(
                title=args.title or doc["title"],
                source_url=args.url or doc["source_url"],
                license=args.license or doc["license"],
                version=args.version or doc["version"],
            )
    else:
        docs = list(load_documents(args.source_dir))
    if not docs:
        parser.error("No documents found")
    with SessionLocal.begin() as db:
        count = ingest_many(db, docs, args.chunk_size, args.overlap)
    print(f"Indexed {count} changed documents out of {len(docs)}.")


if __name__ == "__main__":
    main()
