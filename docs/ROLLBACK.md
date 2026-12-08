# Rollback

Rollback redeploys a previously published commit. It does not reset GitHub `main` and it does not restore an older database backup.

The production Publishing page enables rollback only when:

- you are on the production server,
- the target release was published,
- its recorded Alembic revision matches the current revision,
- `DEPLOY_ENABLED=true` and `GITHUB_TOKEN` are set.

If the schema has moved on, the API returns HTTP 409 and the published version stays where it is. Fix forward with a new release, or restore a backup only through the separate procedure in `docs/BACKUP_AND_RECOVERY.md`.

Visibility, private links, users, and mail settings are stored in the database and are not switched by a rollback.
