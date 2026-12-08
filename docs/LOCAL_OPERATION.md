# Local operation

Syncora has two runtimes on this computer. They do not share a database.

| | Development | Local production |
| --- | --- | --- |
| Start | `npm run frontend` and `npm run backend` | `npm run production:start` |
| Address | `http://127.0.0.1:8600` | `http://127.0.0.1:8700` |
| API | `127.0.0.1:8500` | `127.0.0.1:8710`, reached only through port 8700 |
| Audit | `127.0.0.1:8501` | `127.0.0.1:8711` |
| Data | the development database | `runtime/production/syncora.db` |
| Code | the working tree | the last local release snapshot |

Closing Cursor does not stop local production. The supervisor is a separate process.

```powershell
npm run production:status
npm run production:stop
npm run production:restart
npm run production:local
npm run production:external
npm run production:rollback
```

`production:local` refuses public host names. `production:external` switches to private mode so invitations work again; it does not turn on worldwide public access and it does not edit DNS. `production:rollback` points port 8700 at the previous snapshot and does not restore the database. The first local administrator password is written once to `runtime/production/admin-once.txt`.

## Operating modes

All three modes use the production database for that runtime. Switching modes does not switch to the development database.

- **Public** — the published site can be reached through the official domain when that domain is connected later.
- **Private** — the site stays online and only invitations or an administrator session can enter.
- **Local only** — requests whose direct connection is not loopback, or whose Host is not `localhost` / `127.0.0.1`, are refused. A tunnel that is still running cannot impersonate localhost by sending `X-Forwarded-For`.

Maintenance stays a separate switch.

The development server defaults to public so local sign-in on port 8600 keeps working. A new local production database defaults to local only.

## First local release

The production address serves a snapshot, not the files you are editing.

```powershell
npm run production:publish -- 0.1.1 "First local release"
npm run production:start
```

The command refuses a dirty Git tree, runs the API and frontend tests, and builds a same-origin frontend. GitHub is not required. The release is marked `local` and is not made public.

Open `http://127.0.0.1:8700`. The first administrator password is created by the local bootstrap rules in `.env` only when `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` are present in the environment of the production process. Otherwise sign-in is unavailable until those values are set and the process is restarted on an empty database.

Local administrator recovery uses `PLATFORM_RECOVERY_CODE` on that same process. It does not call Microsoft or any other network service.

## Offline

Core screens, icons, scripts, and styles are served by Syncora. The font stack uses Segoe UI and other fonts already on the computer. Sign-in, refresh tokens, permissions, and the local database do not need the internet.

These stay unavailable without a network, and the app records the failure instead of crashing:

- Microsoft Graph mail
- GitHub status and GitHub publishing
- DNS and the public domain
- A Cloudflare tunnel, which is not configured

An internet check is a real two-second connection attempt. If it fails, the admin page says unavailable.

## Disconnect the domain later

Stopping a tunnel, removing DNS, or losing internet does not stop `npm run production:start`. Use `npm run production:local` or the Website & Domain page to refuse public host names. Do not change GoDaddy from these commands. Reconnect later by switching the mode back to private or public after the domain is actually pointed at a server. That step is still not done.
