# Publishing

Production changes only when a platform administrator publishes an approved commit from the production server. Local edits, commits, and pushes do not deploy Syncora.

## Where to work

1. Keep developing with `npm run frontend` and `npm run backend`.
2. Open `http://localhost:8600/platform/publishing` as a platform administrator.
3. The screen is labeled DEVELOPMENT. It reads this checkout with Git. It cannot see syncora.life and it refuses Publish Update.

## What the status means

- `uncommitted_changes` — files are modified and have not been committed.
- `unpushed_commits` — local commits are not on `origin/main`.
- `merge_required` — local and `origin/main` have diverged. The panel does not merge or reset them.
- `ready_to_publish` — GitHub `main` and the published commit differ.
- `development_computer_offline` — the development agent has not reported, so the panel does not claim the working tree is up to date.
- `up_to_date` — the published commit matches GitHub `main` and the development computer has reported a clean tree.

Secret files, local databases, and `dist/` are ignored.

## Publish from production

After the VPS is running and `GITHUB_TOKEN` plus `DEPLOY_ENABLED=true` are set only in `.env.production`:

1. Review the commit on the production Publishing page.
2. Prepare the release and choose patch, minor, or major. The next number is suggested from the last published version. The application version in source is `0.1.0`; nothing has been published yet.
3. Enter the title and release notes.
4. Approve the exact commit with your password.
5. Click Publish Update and confirm the same commit.
6. GitHub Actions workflow `Publish release` runs only by manual dispatch. It checks out that SHA, runs tests, and builds the frontend with the production API address.
7. The release stays `publishing` until GitHub reports success. A failed check leaves the previous published version in place.
8. Visibility and Microsoft 365 mail are not changed.

`DEPLOY_HOST` is not set and the workflow stops before any server command. That is intentional until you approve a host.

## Development agent

See `docs/DEVELOPMENT_AGENT.md`. If it is stopped, production keeps serving the published version.
