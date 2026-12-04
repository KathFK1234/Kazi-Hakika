#!/bin/sh
# Web service entrypoint: migrate as the owner, then serve as kazi_app.
set -eu

# A database asleep (Railway Serverless) takes a few seconds to wake: wait
# for it rather than fail the start.
python -m app.wait_db

if [ -n "${MIGRATIONS_DATABASE_URL:-}" ]; then
    alembic upgrade head
    # kazi_app's login password comes from KAZI_APP_DB_PASSWORD.
    python -m app.app_role
    # Admin rights come only from ADMIN_EMAILS (the app role can't grant them).
    python -m app.admins
fi
# The app process never sees the owner credentials.
unset MIGRATIONS_DATABASE_URL

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --http app.server:DeadlineProtocol \
    --workers 1 \
    --limit-concurrency 64 \
    --timeout-keep-alive 5 \
    --no-server-header \
    --no-access-log \
    --timeout-graceful-shutdown 10
