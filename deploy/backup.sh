#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p backups
COMPOSE="docker compose --env-file .env.production -f docker-compose.prod.yml"
$COMPOSE exec -T postgres pg_dump -U "${POSTGRES_USER:-syncora}" -d "${POSTGRES_DB:-syncora}" --format=custom > "backups/syncora-${STAMP}.dump"
$COMPOSE exec -T mongodb mongodump --archive --gzip > "backups/syncora-mongo-${STAMP}.archive.gz"
echo "Wrote backups/syncora-${STAMP}.dump and backups/syncora-mongo-${STAMP}.archive.gz"
