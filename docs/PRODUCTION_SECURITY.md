# Production security

## Public surface

Caddy listens on 80 and 443. Port 80 redirects to HTTPS. Certificates renew by themselves while the A records point at the server.

These stay on the Docker network and have no published ports:

- PostgreSQL
- MongoDB
- FastAPI port 8500
- Audit service port 8501
- The frontend container port 8600

The firewall on the VPS should allow 22, 80, and 443 only.

## Browser sessions

The access token stays in `sessionStorage` and expires after `ACCESS_TOKEN_MINUTES` (15 by default). The refresh token is an opaque random value. The database stores only its SHA-256 hash. Each refresh revokes the previous token and sets a new cookie.

The cookie is:

- Name `syncora_refresh`
- `HttpOnly`
- `Secure` whenever `ENVIRONMENT=production` (or `COOKIE_SECURE=true`)
- `SameSite=Lax`
- Path `/api/v1/auth`
- Host-only on `api.syncora.life` unless you set `COOKIE_DOMAIN`

`app.syncora.life` and `api.syncora.life` are the same site, so `SameSite=Lax` is sent on credentialed API calls. `CORS_ORIGINS` must be the exact app origin `https://app.syncora.life`. A wildcard origin is rejected at startup when credentials are in use. The development origin regex is ignored unless `ENVIRONMENT=development`.

Logout revokes the saved refresh token and deletes the cookie with the same path and flags.

## Other controls that stay as they are

- Argon2 password hashes
- Login rate limit: 30 attempts per identifier per 5 minutes, plus the existing public limits
- Permission checks on every request, including tenant filters
- Audit events sent to the private ASP.NET service with `X-Service-Key`
- Upload size capped at 25 MB (`UPLOAD_MAX_BYTES`) and 30 MB at the proxy
- Production `/health` returns only status and service name
- Unhandled errors are logged on the server and returned to the client as a generic message

## Startup checks

When `ENVIRONMENT=production`, the API refuses to start if any of these are true:

- `JWT_SECRET` is short or still a placeholder
- `AUDIT_SERVICE_KEY` is short or still the development key
- `DATABASE_URL` is not PostgreSQL
- `CORS_ORIGINS` is empty, `*`, or not HTTPS
- `CORS_ORIGIN_REGEX` is set
- `PUBLIC_APP_URL` or `PUBLIC_API_URL` is not HTTPS
- `COOKIE_SECURE` is false
- `TRUSTED_HOSTS` has no public hostname
- Email is enabled without a complete Graph configuration

`localhost` and `127.0.0.1` are in `TRUSTED_HOSTS` so the container health check can call `/health`. Those names are not reachable from the internet because the API port is not published.

## Logs

Compose rotates container logs at 10 MB, five files per service. The API log records the exception type and path for server errors. It does not record passwords, refresh cookies, or `Authorization` headers.

Failed sign-ins return HTTP 401. Repeated attempts return HTTP 429 from the login limiter.
