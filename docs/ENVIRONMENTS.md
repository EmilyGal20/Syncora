# Environments

| | Development | Production |
| --- | --- | --- |
| Address | `http://127.0.0.1:8600` | `http://127.0.0.1:8700`, and later `https://app.syncora.life` |
| API | `http://127.0.0.1:8500` | `https://api.syncora.life` |
| Audit | `http://127.0.0.1:8501` | private Docker network |
| Database | local SQLite or the dev Postgres in `docker-compose.yml` | the volume in `docker-compose.prod.yml` |
| Secrets | `.env` | `.env.production`, not committed |
| Default visibility | public, so local sign-in keeps working | private until you switch it |
| Publish Update | refused | allowed only with deployment configuration |

A development administrator is not a production administrator. The browser on localhost talks to the local API. Production actions require a signed-in platform administrator on the production site, with that site's own JWT secret.

Do not copy `syncora.db` or the dev Postgres volume onto the server. Schema migrations travel with the release. Data does not.

`apps/web/dist` is generated. The Docker image and the GitHub build create a new `dist` from the approved commit. A previously committed copy must not be treated as the production build.
