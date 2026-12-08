#!/bin/sh
set -eu
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8500 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-*}"
