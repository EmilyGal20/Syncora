#!/bin/sh
set -eu
if [ "$#" -ne 1 ]; then
  echo "Usage: deploy/restore.sh backups/syncora-YYYYmmddTHHMMSSZ.dump" >&2
  exit 1
fi
cd "$(dirname "$0")/.."
COMPOSE="docker compose --env-file .env.production -f docker-compose.prod.yml"
$COMPOSE exec -T postgres pg_restore -U "${POSTGRES_USER:-syncora}" -d "${POSTGRES_DB:-syncora}" --clean --if-exists < "$1"
echo "Restored $1"
