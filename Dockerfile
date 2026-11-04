# VaultIQ API image.
#
# Two stages: the builder installs dependencies, the runtime image only
# copies the result. That keeps the final image small and free of build tools.

# ---- Stage 1: install dependencies ---------------------------------------
FROM python:3.12-slim AS builder

# uv is the dependency manager used in development; pin it so builds repeat.
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Copy only the dependency files first, so this slow layer is cached until
# the dependencies actually change.
COPY pyproject.toml uv.lock ./

# --frozen: use uv.lock exactly. --no-dev: skip test and lint tools.
# Add "--extra aws" when STORAGE_BACKEND=s3 (see the build arg in docker-compose.yml).
ARG UV_EXTRAS=""
RUN uv sync --frozen --no-dev ${UV_EXTRAS}


# ---- Stage 2: runtime -----------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    # Where FastEmbed keeps the embedding model. Mount a volume here so the
    # download happens once, not on every container start.
    FASTEMBED_CACHE_PATH=/models

# Run as a normal user: a bug in the app should not give root inside the container.
RUN groupadd --system --gid 10001 vaultiq \
    && useradd --system --uid 10001 --gid vaultiq --home-dir /app --shell /usr/sbin/nologin vaultiq \
    && mkdir -p /models /app/storage \
    && chown -R vaultiq:vaultiq /models /app

WORKDIR /app

COPY --from=builder --chown=vaultiq:vaultiq /app/.venv /app/.venv

COPY --chown=vaultiq:vaultiq alembic.ini ./
COPY --chown=vaultiq:vaultiq alembic ./alembic
COPY --chown=vaultiq:vaultiq app ./app
# Used by the seed script and the evaluation, both runnable inside the container.
COPY --chown=vaultiq:vaultiq scripts ./scripts
COPY --chown=vaultiq:vaultiq sample_docs ./sample_docs
COPY --chown=vaultiq:vaultiq evaluation ./evaluation

USER vaultiq

EXPOSE 8000

# Healthy once the API answers. The Python one-liner avoids installing curl.
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"

# Apply database migrations, then start the server. "exec" lets uvicorn
# receive stop signals so the container shuts down cleanly.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
