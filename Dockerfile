# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# base: application code + runtime dependencies
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-deps .

# ---------------------------------------------------------------------------
# test: everything from base plus the test suite
#   docker build --target test -t soulseek-bot-test .
#   docker run --rm soulseek-bot-test
# ---------------------------------------------------------------------------
FROM base AS test

COPY requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

COPY tests/ tests/
CMD ["python", "-m", "pytest", "-v"]

# ---------------------------------------------------------------------------
# runtime: the bot itself, as a non-root user
# ---------------------------------------------------------------------------
FROM base AS runtime

# Ports peers connect back to for search results and transfers (see .env.example).
EXPOSE 60000 60001

RUN useradd --create-home --uid 1000 bot \
    && mkdir -p /data/downloads /data/state \
    && chown -R bot:bot /data
USER bot

CMD ["python", "-m", "soulseek_bot"]
