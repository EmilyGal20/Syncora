# Deploy Syncora

This guide puts the existing application on a Linux server and serves it at `https://app.syncora.life`. It does not buy a server, change GoDaddy, or publish your development computer.

Local development stays on your machine:

```powershell
npm run frontend
npm run backend
```

Frontend `http://localhost:8600`, API `http://127.0.0.1:8500`, audit `http://127.0.0.1:8501`.

## 1. What to rent

Rent one Linux VPS with a public IPv4 address. Ubuntu 24.04 LTS is a good fit.

| Resource | Minimum | Why |
| --- | --- | --- |
| CPU | 2 vCPU | API, PostgreSQL, MongoDB, and the audit service run together |
| Memory | 4 GB | PostgreSQL and MongoDB need most of it |
| Disk | 40 GB SSD | Database, uploads, and images |
| Traffic | 2 TB | Ordinary office use |
| Ports | 22, 80, 443 | SSH, HTTP redirect, HTTPS |

Typical cost in 2026 is about $8–20 per month (Hetzner CX22, DigitalOcean 4 GB, or a similar 2 vCPU / 4 GB plan). Add the provider’s backup option if you want a second copy outside the server.

You do not need Tailscale, a VPN, or a machine on your home network.

## 2. Prepare the server

SSH in as a user who can use `sudo`. Then:

```bash
sudo apt update && sudo apt install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

Log out and back in so the `docker` group applies.

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Do not open 5432, 27017, 8500, 8501, or 8600.

## 3. Put the code on the server

```bash
git clone https://github.com/EmilyGal20/Syncora.git
cd Syncora
git checkout APP
cp .env.production.example .env.production
```

Generate two secrets and paste them into `.env.production`. Use the same password in `POSTGRES_PASSWORD`, `DATABASE_URL`, and `AUDIT_DATABASE_URL`.

```bash
openssl rand -hex 32
openssl rand -hex 32
```

Replace every `replace-with-...` value. Set `BOOTSTRAP_ADMIN_EMAIL` and a unique `BOOTSTRAP_ADMIN_PASSWORD` of at least 12 characters. The API creates that administrator only when the database has no users, and the first sign-in asks for a new password. After you have signed in, delete `BOOTSTRAP_ADMIN_PASSWORD` from `.env.production` and restart the API. Leave `EMAIL_ENABLED=false` until `docs/EMAIL_CONFIGURATION.md` is finished.

## 4. Start Syncora

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
docker compose --env-file .env.production -f docker-compose.prod.yml ps
```

What this does:

- Builds the React app with `VITE_API_BASE_URL=https://api.syncora.life`.
- Starts FastAPI without reload, then runs `alembic upgrade head`.
- Starts the audit service on the private network and applies its PostgreSQL migration.
- Stores PostgreSQL, MongoDB, uploads, and certificates in Docker volumes.
- Publishes only ports 80 and 443 through Caddy.

The first start fails certificate issuance until DNS points at this server. That is expected. Continue with DNS, then run the same `up -d` command again.

## 5. DNS

Add the records in `docs/DNS_SETUP.md`. The A-record value is the VPS public IPv4 address shown by the hosting panel. Do not use your home IP.

After DNS has propagated:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml restart caddy
```

Caddy requests certificates from Let’s Encrypt and renews them automatically. The account email in `deploy/Caddyfile` is `cosupport@syncora.life`.

## 6. Check from a phone on mobile data

Turn off Wi-Fi so you are not on the server’s network.

1. Open `https://app.syncora.life`.
2. Confirm the lock icon and that the certificate is issued to `app.syncora.life`.
3. Sign in with `BOOTSTRAP_ADMIN_EMAIL` and the bootstrap password, then set a new password.
4. Open `https://api.syncora.life/health`. The public response is only `{"status":"healthy","service":"syncora-api"}`.
5. Open `https://syncora.life` and confirm it lands on `https://app.syncora.life`.
6. Create a task, upload a file, and leave the dashboard open for a few seconds so the WebSocket stays connected.

Create the first administrator with a one-off command after the database is up, or restore a backup that already contains users. Do not reuse `ChangeMe123!`.

## 7. Update later

On the server:

```bash
cd ~/Syncora
bash deploy/backup.sh
git pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
```

The API container applies new Alembic revisions before it serves traffic. If the new version is bad:

```bash
git checkout <previous-commit>
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
```

If a migration already changed data, restore the dump from `docs/BACKUP_AND_RECOVERY.md` before switching back.

Changing public or private access does not change DNS, certificates, or Microsoft 365 mail. Publishing a release does not change the visibility mode. Both are described in `docs/PUBLISHING.md`.

## 8. Where the pieces sit

| Public name | Reaches | Private |
| --- | --- | --- |
| `syncora.life`, `www.syncora.life` | Redirect to the app | |
| `app.syncora.life` | Nginx static React app | Container port 8600 |
| `api.syncora.life` | FastAPI | Container port 8500 |
| — | PostgreSQL | No published port |
| — | MongoDB | No published port |
| — | Audit service | No published port |

There is no public landing site in the running app, so the apex domain redirects to the application.
