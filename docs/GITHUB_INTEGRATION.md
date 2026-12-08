# GitHub integration

Repository: `https://github.com/EmilyGal20/Syncora.git`.

The API reports GitHub as connected only when `GITHUB_TOKEN` is set on that server. Until then the Publishing page says GitHub is not connected. No token is stored in Git or sent to the browser.

Recommended token scope: read repository contents and metadata, plus `Actions: write` if the production server is allowed to dispatch `Publish release`. Do not grant repository administration or account-wide access.

Webhook: `POST /api/v1/webhooks/github` with `X-Hub-Signature-256`. Set `GITHUB_WEBHOOK_SECRET` to the same value configured in GitHub. Unsigned deliveries are rejected. A repeated `X-GitHub-Delivery` id is ignored.

`.github/workflows/ci.yml` runs tests and the frontend build on pushes and pull requests. It does not deploy.

`.github/workflows/release.yml` runs only from `workflow_dispatch` for one commit SHA and one version. Pushing or merging to `main` does not start it.
