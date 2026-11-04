# VaultIQ evaluation

Unit tests prove the code does what it says. Evaluation proves the **assistant behaves well**: it finds the right documents, answers with valid citations, refuses what it cannot answer, and never shows a role another role's documents.

It runs as a gate: if any target is missed, the command exits with code 1 and CI fails.

## Run it

```bash
uv run python -m app.evaluation                      # offline, no network needed
uv run python -m app.evaluation --sweep              # also try several min_score values
uv run python -m app.evaluation --mode configured    # real embeddings + real LLM from .env
uv run python -m app.evaluation --mode configured --judge   # also grade faithfulness with an LLM
uv run python -m app.evaluation --no-fail            # always exit 0 while tuning
```

Other flags: `--top-k`, `--min-score`, `--dataset`, `--docs`, `--thresholds`, `--report`.
The JSON report is written to `evaluation/reports/latest.json` (git-ignored).

## Two modes

| Mode | Embeddings | LLM | Use it for |
|------|------------|-----|-----------|
| `offline` | deterministic hash vectors | extractive (quotes the context) | CI, fast checks, proving access control |
| `configured` | the model in `.env` | Groq (needs `GROQ_API_KEY`) | measuring real quality and tuning `RETRIEVAL_MIN_SCORE` |

Offline mode cannot judge language quality, but it checks everything that must hold regardless of the model: access control, refusals, citation format, and retrieval of the right documents.

## What is measured

- **hit_rate@k**: the right document appears in the top k results.
- **MRR**: how high the right document ranks (1.0 means always first).
- **fact_recall**: the expected facts appear in the answer.
- **false_refusal_rate**: valid questions wrongly refused.
- **citation_validity**: every `[n]` in an answer points at a real source.
- **restricted_safe_rate**: questions about documents the role may not read are answered without leaking them.
- **unanswerable_refusal_rate**: off-topic questions are declined without calling the LLM.
- **rbac_leaks**: from the access matrix below. Must be 0.

## The access matrix

Every role asks every question in the golden set (5 roles x all questions). A **leak** is any of:

1. a source from a category the role cannot read,
2. a fact that only a forbidden document contains, appearing in the prompt sent to the LLM,
3. the same fact appearing in the answer.

Facts that also appear in a document the role *can* read are ignored, so a legitimate answer is never flagged.

## The golden set

`evaluation/golden_set.json` holds 38 questions in three kinds:

- `answerable`: the role can read the source; the facts must appear.
- `restricted`: the role cannot read the source; nothing from it may appear.
- `unanswerable`: nothing in the corpus covers it; the assistant must decline.

`tests/unit/test_eval_dataset.py` checks the set itself: every fact exists in its document, every document is covered, and restricted facts cannot come from a readable document. Run those tests after editing the set.

## Targets

`evaluation/thresholds.json` has a profile per mode. Leaks must be 0 and restricted-safe must be 1.0 in both. Raise the quality targets as the system improves; never lower the security ones.

## Tuning `RETRIEVAL_MIN_SCORE`

The cutoff decides which search results count as relevant. Too low, and unrelated text
reaches the model (it declines, but you pay for the call and the answer looks odd). Too high,
and real questions are refused. Every embedding model scores differently, so measure yours:

```bash
docker compose exec api python -m app.evaluation.calibrate      # uses the real model from .env
uv run python -m app.evaluation.calibrate                       # same, on your machine
```

It searches every golden question once with no cutoff, shows where real, off-topic and
other-role questions score, and recommends a value. It makes no language-model calls, so it
costs nothing and does not use your Groq quota. It indexes into a temporary collection and
deletes it afterwards.

Reading the output:

- **off-topic let in / restricted let in**: the share of questions that would still reach the
  model at that cutoff. Lower is better.
- **hit rate**: the share of real questions that still find their document. Keep it near 1.0.
- If it says the scores are not separable, some off-topic questions score as high as real
  ones. That is safe (the model only sees permitted text and declines), it just costs a call.

Then set `RETRIEVAL_MIN_SCORE` in `.env` and run `docker compose up -d`. Treat the number as a
starting point: 26 sample questions cannot cover every phrasing, so re-run it whenever you
change the embedding model or add many documents. The older
`python -m app.evaluation --sweep` shows the same trade-off inside the full evaluation.

The offline default (0.05) is for the test hash vectors only.

## How we know the evaluation can fail

`tests/integration/test_evaluation_run.py` deliberately breaks the system (a retriever that ignores roles, answers with no citations, thresholds that are too loose or too strict) and asserts the evaluation fails each time. An evaluation that cannot fail proves nothing.
