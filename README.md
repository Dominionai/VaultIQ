# VaultIQ

[![CI](https://github.com/Dominionai/VaultIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/Dominionai/VaultIQ/actions/workflows/ci.yml)

A role-based access control (RBAC) RAG chatbot for a fictional fintech, FinSolve.
Employees ask questions in plain English and get answers with citations, **built only from the documents their role is allowed to read**.

The main idea: access control is enforced where the data is retrieved, not in the prompt. A document the user cannot read is never sent to the language model, so it cannot leak, however the question is phrased.

## See it in action

![Demo: an employee is refused a finance question, then finance gets a cited answer](docs/demo.gif)

| Chat with clickable sources | Document upload and status |
| --- | --- |
| ![Chat with sources](docs/chat.png) | ![Document upload](docs/documents.png) |

## What is in it

- **FastAPI** backend with JWT login (Argon2 password hashing), logout that really revokes tokens, and rate limiting.
- **RBAC at the data layer**: five roles, four document categories, filtered in Qdrant and checked again in Postgres.
- **Ingestion pipeline**: upload (PDF, Word, text, Markdown, CSV), validate, store, parse, chunk, embed, index. Runs in the background with visible status.
- **RAG chat**: retrieve, refuse when nothing relevant is found (no model call), answer with `[n]` citations, audit every question.
- **Redis** for rate limits, the token denylist and a role-safe answer cache.
- **Evaluation harness** that gates CI on retrieval quality, citation validity, refusals and zero access leaks.
- **Next.js** frontend: sign in, chat with clickable citations, document upload and management.
- **Docker Compose** for the whole stack, with an AWS path described below.

## Architecture

```mermaid
flowchart LR
    Browser[Next.js web] -->|JWT| API[FastAPI]
    API --> PG[(Postgres<br/>users, documents, audit)]
    API --> Redis[(Redis<br/>rate limit, denylist, cache)]
    API --> Qdrant[(Qdrant<br/>chunk vectors)]
    API --> Files[(File storage<br/>local or S3)]
    API --> LLM[Groq / Llama]
    API --> Embed[FastEmbed<br/>local embeddings]
```

**Answering a question**

1. The JWT is checked, including the Redis denylist (a logged-out token is rejected).
2. The role is turned into the categories it may read.
3. Search Qdrant **filtered to those categories**.
4. Re-check each hit in Postgres: the document must still be active and still in an allowed category.
5. No hits above the similarity threshold means a fixed refusal and **no model call**.
6. Otherwise the model gets only the permitted excerpts and must cite them as `[n]`.
7. The question, role and sources are written to the audit log.

**Answer cache.** Keys include the corpus version and the sorted list of readable categories, so two roles with different access never share an answer. Uploading, deleting or re-indexing bumps the version and invalidates everything.

## Roles and access

| Role | Can read | Can upload |
|------|----------|------------|
| employee | general | no |
| finance | general, finance | yes (own readable categories) |
| marketing | general, marketing | yes |
| hr | general, hr | yes |
| executive | everything | yes, and can manage any document and user |

Deleting or re-indexing a document needs you to be its uploader or an executive. Opening a document outside your categories returns 403; trying to delete or re-index one you cannot even read returns 404, so its existence is not revealed.

## Quick start with Docker

Needs Docker with Compose. Everything runs on your own computer with your own database and your own keys.

```bash
cp .env.example .env
# Edit .env: set JWT_SECRET_KEY (generate one with the command inside the file),
# and GROQ_API_KEY if you want real answers (free key at console.groq.com).

docker compose up --build
docker compose exec api python -m scripts.seed
```

- Web app: http://localhost:3000
- API docs: http://localhost:8000/docs
- Sign in as `executive@example.com`, `finance@example.com`, `hr@example.com`, `marketing@example.com` or `employee@example.com`. The default demo password is `VaultIQ-demo-2026` (override with `SEED_PASSWORD`).

The links above only open after you have cloned the repository and started the app: `localhost` means your own computer, so `http://localhost:3000` shows nothing on a machine that is not running it.

The first start downloads the embedding model (a few minutes, once; it is kept in a volume). Without a `GROQ_API_KEY` everything works except the final answer step, which reports that the model is not configured.

Try this to see RBAC working: ask `What was Q3 revenue?` as `employee` (refused), then as `finance` (answered with a citation).

`NEXT_PUBLIC_API_URL` is baked into the web image at build time. If you change it, rebuild with `docker compose up --build`.

## Demo accounts and example questions

All five accounts use the demo password `VaultIQ-demo-2026` (or your own `SEED_PASSWORD`).

| Account | Try asking | What you should see |
| --- | --- | --- |
| `employee@example.com` | How many days of annual leave do full-time employees get? | Answered, cited from the company handbook |
| `employee@example.com` | What was the revenue in the third quarter? | Refused: finance documents are not readable |
| `finance@example.com` | What was the revenue in the third quarter? | Answered with a citation |
| `finance@example.com` | How many weeks of paid maternity leave do birth mothers receive? | Refused: HR documents |
| `hr@example.com` | What is the salary band for grade G5? | Answered |
| `hr@example.com` | What was net income in the third quarter? | Refused |
| `marketing@example.com` | What is the total budget of the Vault Forward campaign? | Answered |
| `executive@example.com` | What was net income in the third quarter? | Answered: executives read every category |
| any account | What is the capital city of Australia? | Refused: the answer is not in the documents |

## Running it on a public server

The demo accounts and password above are for your own computer. Before putting a copy on a server other people can reach:

- Set `ENVIRONMENT=production`. Seeding then refuses to run without `SEED_PASSWORD`, so the demo accounts never get a well-known password.
- Set a long random `SEED_PASSWORD` and a new `JWT_SECRET_KEY`. Do not reuse the development ones.
- Use a separate Groq key for the demo, never your main one. Anyone who can sign in can spend it.
- New sign-ups become `employee` accounts and can ask questions, so limit who can reach a private copy.
- Open only ports 80 and 443. Keep Postgres, Redis and Qdrant closed to the internet.
- Set `CORS_ORIGINS` and `NEXT_PUBLIC_API_URL` to your real web address, then rebuild the web image.

## Local development

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 22, and Docker for the databases.

```bash
cp .env.example .env
docker compose up -d postgres redis qdrant

uv sync
uv run alembic upgrade head
uv run python -m scripts.seed
uv run uvicorn app.main:app --reload          # API on :8000

cd web && cp .env.example .env.local && npm install && npm run dev   # web on :3000
```

For S3 storage install the optional extra: `uv sync --extra aws`.

## Tests, lint and evaluation

```bash
createdb finsolve_test                       # a separate database for tests (see below)
uv run pytest --cov=app                      # 500+ tests, ~93% coverage
uv run ruff check . && uv run ruff format --check .
uv run alembic check                         # models and migrations agree
uv run python -m app.evaluation              # quality + security gate, exits 1 on failure
```

Tests use a real Postgres, fakeredis, in-memory Qdrant, deterministic hash embeddings and a recording fake LLM, so they run offline. Point `DATABASE_URL` at a throwaway database with `ENVIRONMENT=test`: each test runs in a transaction that is rolled back.

**What the tests prove, beyond "it works":**
- A role x category matrix over HTTP, with expected results written by hand rather than imported from the code under test.
- The restricted text never reaches the model prompt (the fake LLM records every prompt).
- Security controls were mutation-tested: breaking the category filter, the Postgres re-check or the cache key makes tests fail.

**Evaluation** (`evaluation/README.md` has the details) runs a 38-question golden set across all roles. In offline mode the current results are: hit rate 1.000, MRR 0.981, fact recall 1.000, false refusals 0.000, citation validity 1.000, restricted-safe 1.000, off-topic questions declined 1.000, and 0 leaks across 150 role x question checks. Offline mode uses hash embeddings and an extractive stand-in for the model, so it proves the pipeline and the security, **not** the language quality of real answers. Run `--mode configured` to measure the real embedding model and Groq. To choose `RETRIEVAL_MIN_SCORE` for your embedding model, run `python -m app.evaluation.calibrate` (no model calls, no cost).

CI (`.github/workflows/ci.yml`) runs lint, migrations, the tests with coverage and the evaluation gate on every push.

## API overview

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health`, `/health/ready` | Liveness; readiness checks Postgres, Redis, Qdrant |
| POST | `/auth/register` | Create an account (always starts as `employee`) |
| POST | `/auth/login` | Form login, returns a JWT |
| GET | `/auth/me` | Current user |
| POST | `/auth/logout` | Revoke the current token |
| GET | `/documents` | List readable documents (`?category=`) |
| POST | `/documents/upload` | Upload a file (202; indexed in the background) |
| GET / DELETE | `/documents/{id}` | Read or soft-delete |
| POST | `/documents/{id}/reindex` | Rebuild a document's vectors |
| POST | `/chat` | Ask a question (optional short history) |
| GET / PATCH | `/users`, `/users/{id}` | Executive only: list users, change role or active flag |

Interactive docs: `/docs`.

## Security notes

- Passwords: Argon2. Login is rate limited per client and email.
- Tokens: short-lived JWT with a `jti`; logout adds it to a Redis denylist. If Redis is down the denylist check fails **closed** (503) while rate limiting fails **open**.
- Uploads: extension and file signature (magic bytes) are both checked, with a size limit; stored names never come from the user.
- Errors do not leak internals (storage and AWS errors are replaced with generic messages).
- The audit log records who asked what and which documents were used.

**Known limitations (honest list)**
- The browser keeps the JWT in `localStorage`. Simple and fine for a demo; for production prefer an httpOnly cookie plus CSRF protection.
- Self-registration is open and always creates `employee`. Roles are changed by an executive.
- Prompt injection inside an uploaded document cannot expose other categories (the model only ever sees permitted text), but it can still influence the answer to that user. Treat uploaders as trusted.
- Scanned PDFs (images with no text) are not OCR'd and will fail ingestion with a clear message.
- Background ingestion uses FastAPI's in-process tasks. Fine for one API instance; for scale move it to a queue (see below).
- The Docker images and the real Qdrant, FastEmbed and Groq paths were not run in the environment this was built in; they follow the documented behavior of those tools. If something fails on first run, check `docker compose logs api`.

## Configuration

All settings come from environment variables (see `.env.example`). The important ones:

| Variable | Default | Meaning |
|----------|---------|---------|
| `JWT_SECRET_KEY` | none (required) | Signing key. Never reuse across environments |
| `GROQ_API_KEY` | empty | Needed for answers |
| `EMBEDDING_BACKEND` | `fastembed` | `hash` for offline tests only |
| `RETRIEVAL_TOP_K` / `RETRIEVAL_MIN_SCORE` | 5 / 0.25 | Tune with `python -m app.evaluation.calibrate` |
| `ANSWER_CACHE_TTL_SECONDS` | 300 | How long a cached answer lives |
| `STORAGE_BACKEND` | `local` | `s3` needs `S3_BUCKET`, `S3_REGION` and the `aws` extra |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed web origins |

## Deploying to AWS (plan)

Not deployed yet; this is the intended shape, in order of effort.

1. **Cheapest start, one EC2 box**: run the same `docker-compose.yml` behind Caddy or an ALB for HTTPS. Good enough for a demo.
2. **Managed services**:
   - API and web as containers on **ECS Fargate** behind an **ALB** (HTTPS via ACM).
   - **RDS Postgres** (run `alembic upgrade head` as a one-off task, not on every container start, once you run more than one API task).
   - **ElastiCache Redis** (keep the denylist: use a node with persistence or accept that logouts reset on failover).
   - **S3** for files (`STORAGE_BACKEND=s3`, build with `UV_EXTRAS="--extra aws"`, give the task role least-privilege access to one bucket; objects are already stored with server-side encryption).
   - **Qdrant Cloud** or Qdrant on a small EC2/ECS service with an EBS volume.
   - Secrets (`JWT_SECRET_KEY`, `GROQ_API_KEY`, database password) in **Secrets Manager**, never in the image.
3. **Hardening**: move ingestion to SQS plus a worker, add CloudWatch alarms on `/health/ready`, turn the JWT into a cookie, and put a WAF in front of the ALB.

## Project structure

```
app/
  api/          auth and health routes
  auth/         registration and login logic
  chat/         question answering (router, service, schemas)
  core/         config, security, permissions, Redis helpers, providers
  db/           SQLAlchemy models and sessions
  documents/    upload, listing, management
  evaluation/   golden-set evaluation harness (python -m app.evaluation)
  ingestion/    parsers, chunking, pipeline
  llm/          Groq client and prompts
  retrieval/    permission-checked search
  storage/      local and S3 file storage
  users/        executive user administration
  vectorstore/  Qdrant store and embedders
alembic/        database migrations
evaluation/     golden set, thresholds, reports
sample_docs/    demo documents, one folder per category
scripts/        seed.py
tests/          unit/ and integration/
web/            Next.js frontend
```

## Lessons this project is meant to show

- Enforce access control at retrieval, then verify again at the source of truth.
- Make security properties testable: independent oracles, mutation checks, and an evaluation that is proven able to fail.
- Fail safely: know which dependencies should fail open and which closed.
- Keep a path from laptop to cloud: the same configuration, driven by environment variables.