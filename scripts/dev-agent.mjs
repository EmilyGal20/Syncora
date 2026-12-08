import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'

const run = promisify(execFile)
const api = (process.env.DEV_AGENT_API || 'http://127.0.0.1:8500').replace(/\/$/, '')
const token = process.env.DEV_AGENT_TOKEN || ''

if (!token) {
  console.error('Set DEV_AGENT_TOKEN. Create it in Platform → Publishing on the server that should receive status.')
  process.exit(1)
}

async function git(...args) {
    const { stdout } = await run('git', args, { cwd: fileURLToPath(new URL('..', import.meta.url)) })
  return stdout.trim()
}

async function report() {
  const commit = await git('rev-parse', 'HEAD')
  const branch = await git('rev-parse', '--abbrev-ref', 'HEAD')
  const porcelain = await git('status', '--porcelain')
  let ahead = 0
  let behind = 0
  try {
    const counts = await git('rev-list', '--left-right', '--count', 'origin/main...HEAD')
    const [left, right] = counts.split('\t')
    behind = Number(left || 0)
    ahead = Number(right || 0)
  } catch {
    ahead = 0
  }
  const response = await fetch(`${api}/api/v1/platform/agents/report`, {
    method: 'POST',
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: JSON.stringify({
      branch,
      commit_sha: commit,
      dirty: porcelain.length > 0,
      ahead,
      behind,
      changed_files: porcelain ? porcelain.split('\n').filter(Boolean).length : 0,
    }),
  })
  if (!response.ok) throw new Error(`Agent report failed: ${response.status}`)
  console.log(new Date().toISOString(), 'reported', branch, commit.slice(0, 12))
}

await report()
setInterval(() => {
  report().catch((error) => console.error(error.message))
}, 30_000)
