#!/usr/bin/env bash
# Builds the demo database: downloads the Stack Exchange dump, loads it, and gives the tables to a
# limited user. The Dockerfile runs this once, while building the image, so the demo starts with
# the data already in place.
#
# Uses PGDATA, PGHOST and PGPORT like the Postgres tools do. Set DUMP to a local copy of
# dba.stackexchange.com.7z to skip the download.
set -euo pipefail
# A locale every system has: Postgres won't start if the inherited one isn't valid.
export LC_ALL=C

dump_url=https://archive.org/download/stackexchange_20250331/stackexchange_20250331/dba.stackexchange.com.7z
dump_md5=31bfc712c84f97c7e6957935808dff4f
work=$(mktemp -d)
trap 'pg_ctl --wait stop > /dev/null 2>&1 || true; rm -rf "$work"' EXIT

dump=${DUMP:-$work/dump.7z}
if [[ -z ${DUMP:-} ]]; then
  curl --fail --location --silent --show-error --output "$dump" "$dump_url"
fi
actual_md5=$( (md5sum "$dump" 2> /dev/null || md5 -r "$dump") | cut -d ' ' -f 1)
if [[ $actual_md5 != "$dump_md5" ]]; then
  echo "checksum mismatch for $dump" >&2
  exit 1
fi
"$(command -v 7zz || command -v 7z)" x -o"$work/raw" "$dump" > /dev/null

# Postgres only listens on a local socket, so trust authentication is enough.
# Postgres's own UTF-8 locale, so the result doesn't depend on which OS locales are installed.
initdb --auth=trust --username=postgres --encoding=UTF8 --locale=C \
  --locale-provider=builtin --builtin-locale=C.UTF-8 > /dev/null
pg_ctl --wait --log="$work/postgres.log" --options="-c listen_addresses='' -k $PGHOST" start > /dev/null

# The app connects as "doctor". It owns the demo database and its tables, so it can build trial
# indexes; it isn't a superuser, so a query can't read server files or run programs.
psql --quiet --username=postgres --dbname=postgres --set=ON_ERROR_STOP=1 \
  --command="CREATE ROLE doctor LOGIN" \
  --command="CREATE DATABASE stackexchange_dba OWNER doctor"
psql --quiet --username=postgres --dbname=stackexchange_dba --set=ON_ERROR_STOP=1 \
  --command="CREATE EXTENSION hypopg"

uv run --no-sync query-doctor load-stackexchange "$work/raw" \
  --database-url "postgresql://doctor@/stackexchange_dba?host=$PGHOST&port=${PGPORT:-5432}"
psql --quiet --username=postgres --dbname=stackexchange_dba --command="VACUUM ANALYZE"
