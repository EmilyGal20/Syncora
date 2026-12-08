# Backup and recovery

Run these commands on the Linux server, from the repository directory. They use the private PostgreSQL container. They do not open the database to the internet.

## Backup

```bash
bash deploy/backup.sh
```

That writes:

- `backups/syncora-<timestamp>.dump` — PostgreSQL custom dump (users, organizations, permissions, business data)
- `backups/syncora-mongo-<timestamp>.archive.gz` — MongoDB archive (notes, support messages, activity documents)

Uploads live in the `syncora_storage` volume (`/data/storage` in the API container). Copy that volume when you need the files too:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T api tar -C /data -czf - storage > "backups/storage-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
```

Schedule a daily run with cron. Example, 02:15 UTC:

```bash
crontab -e
```

```cron
15 2 * * * cd /home/USER/Syncora && bash deploy/backup.sh >> backups/backup.log 2>&1
```

Copy the `backups/` directory to storage outside the VPS. The folder is gitignored.

## Restore PostgreSQL

Stop the API so nothing writes during the restore:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml stop api audit
bash deploy/restore.sh backups/syncora-YYYYMMDDTHHMMSSZ.dump
docker compose --env-file .env.production -f docker-compose.prod.yml start audit api
```

`pg_restore --clean` drops and recreates objects in that database. Take a fresh dump first if the current data might still be needed.

## Restore MongoDB

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T mongodb mongorestore --archive --gzip --drop < backups/syncora-mongo-YYYYMMDDTHHMMSSZ.archive.gz
```

`--drop` replaces the restored collections.

## Restore uploads

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T api tar -C /data -xzf - < backups/storage-YYYYMMDDTHHMMSSZ.tar.gz
```

## Rollback a bad release

1. Run `bash deploy/backup.sh` before every update.
2. If the new containers misbehave and migrations have not been applied, `git checkout` the previous commit and run `docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build`.
3. If a migration already ran, restore the PostgreSQL dump from before the update, then start the previous commit.

Caddy certificates stay in the `caddy_data` volume across rebuilds.
