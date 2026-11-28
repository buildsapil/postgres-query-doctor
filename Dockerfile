# The whole demo in one container: PostgreSQL 18 with the demo data, the API, and the web UI.
# Built for Hugging Face Spaces (port 7860, runs as user 1000), but runs anywhere:
#   docker build -t query-doctor . && docker run -p 7860:7860 -e GOOGLE_API_KEY=... query-doctor

# 1. Build the web UI.
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml ./
RUN npm install --global pnpm@10.15.0 && pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

# 2. Postgres, the app, and the demo data, loaded now so the container starts ready.
FROM python:3.14-slim-trixie
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates curl 7zip \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl --fail --silent --show-error \
        --output /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install --yes --no-install-recommends postgresql-18 postgresql-18-hypopg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.6 /uv /bin/uv

RUN useradd --create-home --uid 1000 user
USER user
ENV PATH=/usr/lib/postgresql/18/bin:$PATH \
    PGDATA=/home/user/pgdata \
    PGHOST=/tmp \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1
WORKDIR /home/user/app

COPY --chown=user pyproject.toml uv.lock .python-version README.md ./
COPY --chown=user src ./src
RUN uv sync --locked --no-dev
COPY --chown=user examples ./examples
COPY --chown=user deploy ./deploy
COPY --chown=user --from=web /web/dist ./web/dist
RUN deploy/load-demo-data.sh

# Public-demo settings: connect as the limited user, trust the Space's proxy for visitors' IPs,
# cap diagnoses (each one runs real queries and spends API quota), and keep statements short.
ENV DATABASE_URL=postgresql://doctor@/stackexchange_dba?host=/tmp \
    FORWARDED_ALLOW_IPS=* \
    QUERY_DOCTOR_DIAGNOSES_PER_HOUR=5 \
    QUERY_DOCTOR_DIAGNOSES_PER_DAY=150 \
    QUERY_DOCTOR_TIMEOUT_S=15 \
    PYDANTIC_AI_NO_BANNER=1
EXPOSE 7860
CMD ["deploy/start.sh"]
