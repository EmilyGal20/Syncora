# Release management

Versions use `MAJOR.MINOR.PATCH`. Patch, minor, and major suggestions come from the latest row in `release_records` with status `published`. If none exists, the suggestions start from the current application line: patch `0.1.1`, minor `0.2.0`, major `1.0.0`. You can type another valid version. Duplicates are rejected.

Statuses stored for a release include `draft`, `approved`, `publishing`, `published`, `failed`, and `rolled_back`.

A release records the Alembic revision present when it was prepared. Rollback to a release with a different revision is rejected so an older application is not pointed at a newer database. Database rollback is a separate, explicit restore described in `docs/BACKUP_AND_RECOVERY.md` and `docs/ROLLBACK.md`.

The published version shown to administrators comes from the database row marked `published`, not from the latest GitHub commit. The public `GET /api/v1/version` response contains only the version number and environment name.
