#!/usr/bin/env bash
# Starts the demo: Postgres in the background, then the app (API and web UI) in the foreground.
set -euo pipefail
# A locale every system has: Postgres won't start if the inherited one isn't valid.
export LC_ALL=C

pg_ctl --wait --log=/tmp/postgres.log --options="-c listen_addresses='' -k $PGHOST" start
exec uv run --no-sync query-doctor serve --host 0.0.0.0 --port "${PORT:-7860}"
