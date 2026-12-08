# Microsoft 365 email

Mailboxes:

- `cosupport@syncora.life` is the mailbox used for support mail.
- `info@syncora.life` is an alias. It is not a second mailbox. Sending from it works only after an administrator grants Send As or Send on Behalf on `cosupport@syncora.life`.

The application does not store the mailbox password and does not use SMTP basic authentication.

## Stay off until this is finished

`.env.production` ships with:

```env
EMAIL_ENABLED=false
EMAIL_PROVIDER=disabled
```

While that is set, support tickets stay inside Syncora and no Graph call is made.

## Application registration

In Microsoft Entra admin center, create an app registration for Syncora.

1. Certificates & secrets: create a client secret. Put the secret value in `GRAPH_CLIENT_SECRET` on the server only.
2. API permissions: application permission `Mail.Send`.
3. Grant admin consent for the tenant. Application permissions do nothing until a Global Administrator consents.
4. Copy the Directory (tenant) ID to `GRAPH_TENANT_ID` and the Application (client) ID to `GRAPH_CLIENT_ID`.

The app sends with the client-credentials flow:

`POST https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token`

scope `https://graph.microsoft.com/.default`

Then:

`POST https://graph.microsoft.com/v1.0/users/{GRAPH_SENDER}/sendMail`

## Mailbox rights

`GRAPH_SENDER` defaults to `cosupport@syncora.life`. That mailbox must exist. Application `Mail.Send` can send as any mailbox in the tenant, so restrict the app with an application access policy before turning email on:

```powershell
Connect-ExchangeOnline
New-ApplicationAccessPolicy -AccessRight RestrictAccess -AppId "<GRAPH_CLIENT_ID>" -PolicyScopeGroupId cosupport@syncora.life -Description "Syncora send only"
Test-ApplicationAccessPolicy -Identity cosupport@syncora.life -AppId "<GRAPH_CLIENT_ID>"
```

To send with the From address `info@syncora.life`, set `GRAPH_SENDER=info@syncora.life` only after Exchange shows Send As for that alias. Until then keep the sender on `cosupport@syncora.life`. `EMAIL_FROM` is the address shown in product copy. `EMAIL_SUPPORT` is where new support tickets are copied when email is on.

## Turn it on

On the server, edit `.env.production`:

```env
EMAIL_ENABLED=true
EMAIL_PROVIDER=graph
GRAPH_TENANT_ID=<directory id>
GRAPH_CLIENT_ID=<application id>
GRAPH_CLIENT_SECRET=<secret>
GRAPH_SENDER=cosupport@syncora.life
EMAIL_SUPPORT=cosupport@syncora.life
```

Then:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d api
```

The API refuses to start if email is enabled and any Graph value is empty.

Messages that can use this sender once a caller invokes `send_email`: user invitations, password reset, verification, security alerts, organization notices, and system notices. The wired path today is a new support ticket, which copies the subject and description to `EMAIL_SUPPORT` only when email is enabled. Other messages stay in the in-app notification center until a later change calls the same function.
