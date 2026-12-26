# Backend verification

## Result on 26 December 2026

The local FastAPI application was exercised against the configured TiDB Cloud database using Python 3.12 on Windows. Tests used synthetic student records. No changes were made to the frontend or deployment.

| Check | Observed result |
| --- | --- |
| Full pytest run with local MiniLM and the opt-in TiDB test | 300 passed, 0 skipped in 82.90 seconds |
| Ruff lint and format | Passed for 101 Python files |
| Alembic | All three revisions applied up to `c2501240ab82`. Repeating the upgrade made no schema changes. |
| Live schema | 15 application tables and `alembic_version`. All application columns present. |
| Vector storage | 47 distinct sources, 47 chunks and 47 non-null `VECTOR(384)` embeddings. No FAISS dependency. |
| Repeated ingestion | First pass added 47 notes. After two notes were clarified, exactly two changed. A repeat import changed zero. |
| Native cosine search | Expected source ranked first for 16 of 16 reference questions. All three negative controls had no results at maximum distance 0.55. |
| TiDB test transaction | Retrieved the inserted vector with a missing embedding also present. Rolled back and checked both the document and chunks were gone. |
| Authorization | Unauthenticated dashboard returned 401. Native registration, sign-in and authenticated profile access succeeded. |
| Cleanup | A separate live count found zero temporary smoke-test accounts or fixture documents. |

Most tests use isolated SQLite and simulated providers. One test uses the configured TiDB database with a rolled-back fixture. The separate live journeys below used FastAPI TestClient with the actual TiDB connection and inference providers. No provider credentials, database passwords, bearer tokens or personal records are included in these notes.

## Live journeys

- Created and retrieved a synthetic profile, generated a 16-hour roadmap, completed a task and checked the updated dashboard.
- Submitted a deliberately weak SQL answer with synthetic voice timing. The interview returned a score and weak topic. The workflow generated a reinforcement proposal and accepted it after explicit approval.
- Asked about stacks and queues, received a verified citation to the bundled data structures note and checked the stored question history.
- Asked how a B-tree differs from a binary search tree. The assistant tried the knowledge base, then searched the web and returned four citations with web grounding and verification disabled. For an unrelated question restricted to local notes, it skipped web search and reported insufficient evidence.
- Analyzed a synthetic resume PDF against a job description, exported the edited content and verified the dashboard combined all three scores using the configured weights.
- Completed all seven builder sections with explicit approval, exported a PDF and analyzed the result. The single scripted example matched all extracted keywords. Keyword coverage is specific to that example.
- Verified NVIDIA and Groq structured responses and Tavily search results. The previous NVIDIA model returned HTTP 404 for this account. The local primary is now Nemotron 3.5 Lightning. Timeouts in live calls exercised the Groq fallback. A Groq-only test also hit a provider rate limit. The builder now requests a section review and the next question together.

## What the measurements mean

The retrieval checks use internal notes and a known question set. Two notes were refined after the first run. The results measure retrieval on those examples. A separate evaluation on unseen questions would be needed to measure generalization. The application verifies citation references and supporting terms. This cannot prove that every generated claim follows from the cited material.

TiDB created the HNSW index `idx_kb_embedding` and the columnar replica reported available. The normal read plan used exact TiKV cosine search. TiFlash reported zero stable rows indexed during this check, including after a compaction request. An index declaration alone does not establish ANN acceleration. The 47 logical embeddings were all present and searchable. See [TiDB index diagnostics](https://docs.pingcap.com/ai/vector-search-index/).

Individual live timings varied with network and provider load. One roadmap request took 35.44 seconds with the 15-second per-call timeout and Groq fallback. One resume analysis took 48.36 seconds. These observations are not throughput or latency guarantees.

## Reproduce the checks

From the backend directory, with the Python environment installed, valid TiDB settings in the local .env file and MiniLM cached, run the read-only check in PowerShell.

```powershell
$env:HF_HUB_OFFLINE = "1"
.\.venv\Scripts\python.exe -m app.scripts.verify_tidb
```

The read-only command checks schema and corpus integrity and tests reference retrieval. It does not run SQL migrations, ingest new documents or generate model answers.

Use `TEST_EMBEDDINGS=1` for the cached-model pytest case. The TiDB integration test requires a process-level `TEST_TIDB_URL` for an explicitly selected migrated database and optionally `TEST_TIDB_CA` for a trusted PEM bundle. Keep these values private. The suite otherwise uses isolated SQLite and mock providers.

## Remaining external validation

- Clerk signature, issuer and expiration checks passed with a local signing fixture. The live Clerk issuer and JWKS settings are empty. Native sign-in works independently.
- Browser capture and playback were outside this backend run. A client must send input mode or aggregate timing to identify voice answers.
- The local Docker engine was unavailable. No deployed service, live browser session, hosted Clerk instance, DeepEval scoring run or production load test is certified by these results.
