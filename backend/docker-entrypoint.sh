#!/bin/sh
set -e
# Only the API container migrates (RUN_MIGRATIONS=1); the worker waits for it to be healthy instead.
if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    alembic -c alembic.ini upgrade head
fi
exec "$@"
