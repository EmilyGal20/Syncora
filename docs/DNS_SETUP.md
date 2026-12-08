# GoDaddy DNS for syncora.life

Change only the website records below. Microsoft 365 mail is already working. Leave every mail record, and leave the GoDaddy nameservers, exactly as they are.

Before editing, open GoDaddy DNS for `syncora.life` and export or screenshot the full list.

## Records to add or replace

`YOUR_SERVER_IPV4` is the public IPv4 address of the VPS from the hosting panel. It is not a home address and it is not filled in here.

`YOUR_SERVER_IPV6` is optional. Add the AAAA rows only when the VPS has a public IPv6 address.

| Type | Name | Value | TTL | Purpose |
| --- | --- | --- | --- | --- |
| A | `@` | `YOUR_SERVER_IPV4` | 600 seconds | `https://syncora.life` |
| A | `www` | `YOUR_SERVER_IPV4` | 600 seconds | `https://www.syncora.life` |
| A | `app` | `YOUR_SERVER_IPV4` | 600 seconds | `https://app.syncora.life` |
| A | `api` | `YOUR_SERVER_IPV4` | 600 seconds | `https://api.syncora.life` |
| AAAA | `@` | `YOUR_SERVER_IPV6` | 600 seconds | IPv6 for the apex, only if the VPS has one |
| AAAA | `www` | `YOUR_SERVER_IPV6` | 600 seconds | IPv6 for www, only if the VPS has one |
| AAAA | `app` | `YOUR_SERVER_IPV6` | 600 seconds | IPv6 for the app, only if the VPS has one |
| AAAA | `api` | `YOUR_SERVER_IPV6` | 600 seconds | IPv6 for the API, only if the VPS has one |

After certificates work, you can raise TTL to 3600 seconds.

## Replace the parked apex record

The current root A record points at GoDaddy parking. Edit that existing A record named `@` and replace its value with `YOUR_SERVER_IPV4`. Do not add a second A record for `@`.

If GoDaddy also has a parking CNAME or domain forwarding for `@` or `www`, remove only that parking or forwarding entry. Do not remove mail CNAMEs.

`www` can be an A record, as in the table, or a CNAME:

| Type | Name | Value | TTL | Purpose |
| --- | --- | --- | --- | --- |
| CNAME | `www` | `syncora.life` | 600 seconds | Same site as the apex |

Use either the A record or the CNAME for `www`, not both.

## Do not change these

Leave these in place when they already exist. Names and values differ by tenant, so copy them from the current GoDaddy page rather than from this document.

- Nameservers
- MX records for Microsoft 365
- TXT SPF (`v=spf1 ...`)
- TXT DMARC (`_dmarc`)
- CNAMEs whose names start with `selector1._domainkey` and `selector2._domainkey`
- CNAME `autodiscover`
- CNAME or TXT records Microsoft created for verification
- SRV records for SIP or federation
- Any other CNAME that points at `outlook.com`, `protection.outlook.com`, or `microsoft.com`

Adding the four website A records does not replace MX or TXT records.

## Check

From a computer that is not the server:

```bash
nslookup app.syncora.life
nslookup api.syncora.life
nslookup -type=MX syncora.life
```

`app` and `api` should show `YOUR_SERVER_IPV4`. The MX answer should still list Microsoft 365.
