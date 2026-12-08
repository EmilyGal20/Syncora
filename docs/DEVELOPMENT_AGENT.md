# Development agent

The production server cannot see files on your computer. The optional agent sends repository metadata out over HTTPS. It does not accept commands, open a shell, or upload file contents.

1. On the server, open Publishing & Releases and create an agent token. It is shown once.
2. On this computer:

```powershell
$env:DEV_AGENT_API = "https://api.syncora.life"
$env:DEV_AGENT_TOKEN = "<token from the server>"
node scripts/dev-agent.mjs
```

For a local test, point `DEV_AGENT_API` at `http://127.0.0.1:8500`.

Stop the process to take the computer offline. Revoke the token in Publishing & Releases to reject further reports. Production continues on the last published release either way.

The agent reports branch, commit, ahead/behind counts, and whether the tree is dirty. It does not commit or push. Commit and push remain Git commands you run yourself.
