# PrepGenius backend

FastAPI serves a single REST application under `/api/v1`. The OpenAPI document is at `/openapi.json` and the local interactive reference is at [localhost:8000/docs](http://localhost:8000/docs).

## Local setup

Run these commands from `backend` with Python 3.12 and uv. Keep an existing `.env` if you have one. For a new local installation, copy [.env.example](.env.example) to `.env` and set the desired values first. The example uses a local SQLite file.

```powershell
uv sync --frozen
uv run --frozen alembic upgrade head
uv run --frozen python -m app.scripts.ingest_kb
uv run --frozen uvicorn app.main:app --reload
```

The first ingestion downloads MiniLM if it is absent from the Hugging Face cache. API startup does not perform migrations, seed data, contact AI providers or load MiniLM. Use `GET /health` for process liveness and `GET /api/v1/health` for database connectivity.

- Set `DATABASE_URL` explicitly or supply `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_HOST`, `MYSQL_PORT` and `MYSQL_DB`. The TiDB URL uses the `mysql+pymysql` driver. Enable `DATABASE_TLS=true` and optionally set `DATABASE_CA` to a PEM CA file. Production requires TLS.
- Use a strong private `JWT_SECRET` of at least 32 bytes to keep native logins valid after restart. Without one, development uses a process-local secret. Clerk sessions require `CLERK_JWT_ISSUER` and `CLERK_JWKS_URL`. The server checks the signature, expiry, issuer and authorized party when present. Set `CORS_ORIGINS` to a JSON array of trusted origins.
- Sign in using Clerk or the existing `/auth/register` and `/auth/login` endpoints. Send `Authorization: Bearer <token>`. Mock access is off by default. Only enable `DEV_MOCK_AUTH=true` in a private local environment. It admits an anonymous development account and explicit mock IDs.
- Configure `NVIDIA_API_KEY` for Nemotron Lightning and `GROQ_API_KEY` for fallback. When both are available, a provider error or timeout on NVIDIA switches that call to Groq. The last provider can retry transient failures up to twice. Set `LLM_PROVIDER=groq` for Groq alone. `LLM_TIMEOUT_SECONDS` applies to individual provider requests. Multi-step workflows may take longer. Tavily uses `TAVILY_API_KEY`. If a search is necessary and unavailable, the assistant reports insufficient evidence.
- Set `ENVIRONMENT=production` on the host. Startup then requires explicit HTTPS CORS, Clerk URLs, TLS, a private JWT secret and disabled mocks. Optional `SENTRY_DSN` enables category-only error reporting. Request contents and provider exception messages are excluded.

## Storage and upgrades

The Alembic head is `c2501240ab82`. Back up a populated database before upgrading. If the earlier app created tables with SQLAlchemy and there is no Alembic version, compare the schema with the initial revisions before stamping the matching revision. Never stamp an empty database. Run migrations once as a release step. The migration copies prior interview transcripts into ordered turn rows and uses session creation time for legacy completed interviews whose completion time was never recorded. Data held only in old process memory cannot be reconstructed from SQL.

| Tables | Purpose |
| --- | --- |
| students, student_profiles | Token identity, optional native credentials and profile context |
| roadmaps, roadmap_phases, roadmap_tasks, roadmap_adaptations | Versioned plans, task status, proposed reinforcement tasks and decisions |
| resume_analyses, resume_builder_sessions | Redacted analysis input, feedback, scores, edited content and resumable drafts |
| interview_sessions, interview_turns | Versioned session state, summaries and ordered graded turns with follow-up links |
| learning_queries | Questions, answers, evidence labels and source references |
| kb_documents, kb_chunks | Shared document metadata, chunk text and 384-dimensional embeddings |
| activity_logs, score_snapshots | Student events and score changes recorded with domain writes |

TiDB Cloud stores application records and MiniLM embeddings together. Alembic creates `kb_chunks.embedding VECTOR(384)` and the [cosine HNSW index](https://docs.pingcap.com/ai/vector-search-index/). On Starter, if the server requests a columnar replica, the migration provisions it for this table. TiDB can choose exact cosine search for small datasets. SQLite and plain MySQL use a local exact scan for development.

The bundled [foundations](knowledge_base/foundations.json) and [placement practice](knowledge_base/placement.json) files contain 47 internal notes. Each `kb://` URL identifies an original note. Ingestion is CLI-only. JSON documents must include title, source_url, license, version and content. The CLI also accepts Markdown, plain text and PDF files, retaining PDF page numbers.

```powershell
uv run --frozen python -m app.scripts.ingest_kb --source-dir ./knowledge_base --chunk-size 900 --overlap 150
```

Use stable, unique source URLs. Unchanged documents skip embedding. A changed document at the same URL replaces its chunks transactionally. Run a single ingestion job at a time. Re-ingest after changing the embedding model. Other vector dimensions require a schema change.

From `backend`, run `uv run --frozen python -m app.scripts.verify_tidb` after ingestion. It checks the migration revision, columns, vector definition, source coverage and retrieval against bundled questions without writing data or calling AI providers. Use `HF_HUB_OFFLINE=1` with the cached model. The check expects the bundled practice corpus. Adding new material can change its rankings and negative controls.

## API walkthrough

All paths in this section are relative to `/api/v1`. The authenticated identity determines ownership. Errors include `status` and `detail`. Expect 401 for missing credentials, 404 for inaccessible objects, 409 for stale actions, 413 for excessive request size, 422 for invalid input, 429 for quotas and 502 or 503 for workflow or provider failures.

1. Call `GET /me` to provision the student. Save the profile with `PUT /profile`. A minimal request for roadmap generation is shown below.

   ```json
   {"target_role":"Backend Developer","company_type":"product","weekly_study_hours":8,"skills":[{"name":"SQL","level":"beginner"}]}
   ```

2. Call `POST /roadmaps` with `{}`. Regeneration requires `{"force_regenerate":true}`. Read versions with `GET /roadmaps`, `GET /roadmaps/active` or `GET /roadmaps/{id}`. Switch with `POST /roadmaps/{id}/activate`. Update an active task with `PATCH /roadmaps/tasks/{id}` using status, title, estimated_hours, due_date, topic_tags or success_criteria. A null due_date clears it. Tasks take 0.5 to 8 hours. The default horizon is 12 weeks. A future deadline sets the horizon in started weeks. All 36 profile roles have dedicated topics and skills. Career goals and target companies inform planning and repairs.
3. Send multipart `resume` plus optional `job_title` and `job_description` to `POST /resumes/analyze`. The default limits are 5 MiB and 10 pages. Unreadable, encrypted and scanned PDFs are rejected. List and retrieve results under `/resumes/analyses`. Compare using `GET /resumes/analyses/compare?a=ID&b=ID`. Deltas are B minus A. Save `{"text":"..."}` with `PUT /resumes/analyses/{id}/improved-content` and download with `POST /resumes/analyses/{id}/export`.
4. Start `POST /resume-builder/sessions` with job_title and job_description. Read the question from the returned session. Post section and answer to `/{id}/answers` under this base path. Answer up to two follow-ups, review the draft and post approved content as `{"content":"..."}` to `/{id}/sections/{section}/approve`. Resume with `GET /{id}`. After all seven approvals use `POST /{id}/export` or `POST /{id}/analyze`. Only approved sections enter the final text. The model can order supplied lines. It cannot introduce new accomplishments through the draft schema.
5. Start `POST /interviews` with `{"role":"Data Analyst","type":"mixed","difficulty":"medium","count":5,"max_followups":1}`. Submit `{"turn_index":1,"answer":"...","input_mode":"voice"}` to `POST /interviews/{id}/answers`. The index must match the current question. The default input mode is text. Speech recognition and synthesis belong to the browser. End early with `POST /interviews/{id}/finish` and the current turn_index after at least one answer. Get history or session detail with `GET /interviews` and `GET /interviews/{id}`. Detailed feedback is revealed after completion.
6. Post only source_type (interview or resume) and source_id to `/roadmaps/active/adaptations`. Review the stored proposal. Apply once with `POST /roadmaps/adaptations/{id}/apply` or reject via `POST /roadmap/adaptations/{id}/action` with `{"action":"reject"}`. The server checks ownership, active version and remaining hours. Client-submitted task lists are rejected. The existing singular /roadmap and /resumes/builder aliases remain available.
7. Send `{"question":"How does binary search work?"}` to `POST /learning/ask`. Read `GET /learning/history` with limit and offset. When the local evidence is weak, the workflow can make one corrective Tavily search, rank combined passages and return citations labeled by source. Include "knowledge base only" in the question to prevent web search. Mixed and web answers report web grounding and remain unverified. Invalid citation indices or unresolved evidence gaps trigger abstention.
8. Read `GET /dashboard`. To erase profile and module data, use `DELETE /me/data`. This retains the sign-in account and shared knowledge base. The next authenticated request provisions an empty profile.

## Scoring and privacy

- The dashboard uses completed task hours divided by total active task hours (40%), latest resume estimate (30%) and mean of the last three completed interviews (30%). It renormalizes over attempted components. A measured zero counts. No attempts produce null. Learning questions have no weight. Scores are preparation indicators only.
- Resume scoring awards 10 points for contact fields, 15 for headings, 10 for extraction and length, 50 for section quality and 15 for description overlap. Without a description, the total is rescaled from 85. ATS readability and job match are reported separately.
- [Interview rubric v1](app/modules/interview/rubric.py) scores correctness, relevance, completeness, clarity and reasoning from the transcript. HR excludes technical correctness. A score below 65 indicates a weak turn. Delivery, accent and tone are outside the rubric.
- Clients can include `"speech_timing":{"duration_ms":30000,"pause_ms":3000,"recognized_word_count":60}` in the answer body. Duration is required within that object. Timing implies voice input. A completed turn reports words per minute, optional pause percentage and whether it used recognized words or the submitted transcript. These estimates are separate from the score.
- The API discards uploaded PDF bytes. Rule-based contact redaction masks common email, phone and address formats before analyzer inference and storage. Unusual formats can evade masking. Check redacted content and restore contact information manually in the edited copy before export. Approved builder sections, student edits, transcripts and question history can contain personal information.
- Services load student-scoped context. The [supervisor](app/graphs/supervisor.py) routes one subgraph per request. Services save validated output and associated events together. Each session turn reloads database state. AI and IP quotas use per-process fixed windows. Run one worker for a shared local quota or enforce distributed limits at the gateway.

## Tests and deployment

```powershell
uv run --frozen python -m pytest -q
uvx ruff@0.17.8 check app tests migrations conftest.py
uvx ruff@0.17.8 format --check app tests migrations conftest.py
```

Tests use fake providers and temporary SQLite databases by default. Set `TEST_EMBEDDINGS=1` and `HF_HUB_OFFLINE=1` with the model cached to measure retrieval. The opt-in integration test reads `TEST_TIDB_URL` and optional `TEST_TIDB_CA` from the process environment. Use a migrated TiDB test database for CI. The round-trip test rolls back its unique fixture and checks that it is gone. See [verification notes](VERIFICATION.md).

Run `uv run --frozen python -m app.scripts.evaluate_learning` against a seeded test corpus for a live comparison with direct prompting. Add `--extra dev` immediately after `uv run` and `--deepeval` after the module name to measure [contextual relevance](https://deepeval.com/docs/metrics-contextual-relevancy) and faithfulness. These commands send evaluation prompts and retrieved content to the configured providers and consume quota.

For Render, set the service root to `backend` and use the Dockerfile. It installs CPU PyTorch and caches MiniLM before switching to a non-root user. Run `alembic upgrade head` as a pre-deploy step, ingest separately, then verify both health endpoints and an authenticated dashboard request. Check memory use under load before choosing the instance. The [backend workflow](../.github/workflows/backend.yml) runs lint, formatting and tests. A manual run adds the image build and optional database check. It does not publish an image or deploy a service.
