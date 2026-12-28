# syntax=docker/dockerfile:1

# 1) Build the React frontend into app/static.
FROM node:26-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# 2) Python runtime: one image for the web service and the daily cron job.
FROM python:3.15-slim-trixie@sha256:63bb298d2b7b88f176f51b5189f54ce6535c997682ea70885d2132f5d473a8a5
# Each password hash takes 19 MiB, and the C library would keep that for every
# thread that ever made one (780 MB measured, of our 512). Above this size it
# gives memory back at once (tests/test_passwords.py measures it).
ENV PYTHONDONTWRITEBYTECODE=1 \
    MALLOC_MMAP_THRESHOLD_=1048576 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

COPY requirements.txt ./
RUN pip install --no-deps -r requirements.txt

# Runs from /srv (no package install), so app/static sits next to the code.
COPY alembic.ini ./
COPY app/ app/
COPY migrations/ migrations/
COPY scripts/ scripts/
COPY --from=web /src/app/static/ app/static/
# Compiled here: the running user can't write to /srv, so every start (and
# every wake from sleep) would compile the code again.
RUN python -m compileall -q --invalidation-mode unchecked-hash app migrations scripts
RUN useradd --system --uid 10001 --no-create-home kazi \
    && chmod 0555 scripts/start-web.sh

USER kazi
EXPOSE 8000
# Web: scripts/start-web.sh. Cron service: python -m app.jobs.daily
CMD ["scripts/start-web.sh"]
