# CI/CD

`Validate` (`.github/workflows/ci.yml`) runs on pushes to `main` and `APP`, and on pull requests:

- API pytest
- frontend Vitest and production build
- audit service tests

`Publish release` (`.github/workflows/release.yml`) starts only when dispatched with a commit SHA and a version. The job checks out that SHA, repeats the tests, and builds the web app with `VITE_API_BASE_URL=https://api.syncora.life`.

The job uses the GitHub environment named `production`. Add required reviewers on that environment before storing `DEPLOY_HOST`. The current final step exits with an error when `DEPLOY_HOST` is missing, and it also exits before running host commands when the secret exists, because no server has been approved. A failed workflow does not mark a release published.

Images are built on the VPS by `docker compose -f docker-compose.prod.yml` from the approved commit. They are not built from a stored `apps/web/dist`.
