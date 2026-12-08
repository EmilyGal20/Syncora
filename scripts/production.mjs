import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createConnection } from 'node:net'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { randomBytes } from 'node:crypto'

const root = fileURLToPath(new URL('..', import.meta.url))
const dir = join(root, 'runtime', 'production')
const pidFile = join(dir, 'supervisor.pid')
const logFile = join(dir, 'production.log')

function python() {
  const win = join(root, '.venv', 'Scripts', 'python.exe')
  return existsSync(win) ? win : 'python'
}

function ensureSecret(name) {
  mkdirSync(dir, { recursive: true })
  const file = join(dir, name)
  if (!existsSync(file)) writeFileSync(file, randomBytes(32).toString('hex'))
  return readFileSync(file, 'utf8').trim()
}

function listening(port) {
  return new Promise((resolve) => {
    const socket = createConnection({ host: '127.0.0.1', port })
    socket.once('connect', () => { socket.end(); resolve(true) })
    socket.once('error', () => resolve(false))
  })
}

function readPid() {
  if (!existsSync(pidFile)) return 0
  const pid = Number(readFileSync(pidFile, 'utf8').trim())
  return Number.isInteger(pid) ? pid : 0
}

function alive(pid) {
  if (!pid) return false
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}

function supervisorEnv() {
  const database = join(dir, 'syncora.db').replace(/\\/g, '/')
  return {
    ...process.env,
    ENVIRONMENT: 'local',
    DATABASE_URL: `sqlite+aiosqlite:///${database}`,
    JWT_SECRET: ensureSecret('jwt.secret'),
    AUDIT_SERVICE_KEY: ensureSecret('audit.key'),
    AUDIT_SERVICE_URL: 'http://127.0.0.1:8711',
    CORS_ORIGINS: 'http://127.0.0.1:8700,http://localhost:8700',
    CORS_ORIGIN_REGEX: '',
    COOKIE_SECURE: 'false',
    PUBLIC_APP_URL: 'http://127.0.0.1:8700',
    PUBLIC_API_URL: 'http://127.0.0.1:8700',
    MONGODB_URI: '',
    PYTHONPATH: join(root, 'apps', 'api'),
    LOCAL_CONTROL_TOKEN: ensureSecret('control.token'),
  }
}

function start() {
  const pid = readPid()
  if (alive(pid)) {
    console.log(`Local production is already running (pid ${pid}) at http://127.0.0.1:8700`)
    return
  }
  mkdirSync(dir, { recursive: true })
  const child = spawn(process.execPath, [join(root, 'scripts', 'production-supervisor.mjs')], {
    cwd: root,
    env: supervisorEnv(),
    detached: true,
    stdio: ['ignore', 'ignore', 'ignore'],
    windowsHide: true,
  })
  child.unref()
  writeFileSync(pidFile, String(child.pid))
  console.log(`Started local production pid ${child.pid}`)
  console.log('Open http://127.0.0.1:8700 after the first publish. Development on port 8600 is unchanged.')
}

function stop() {
  const pid = readPid()
  if (!alive(pid)) {
    console.log('Local production is not running.')
    return
  }
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'inherit' })
  else process.kill(-pid, 'SIGTERM')
  console.log('Stopped local production. Data in runtime/production was kept.')
}

async function status() {
  const pid = readPid()
  console.log(`supervisor: ${alive(pid) ? `running (${pid})` : 'stopped'}`)
  console.log(`app 127.0.0.1:8700: ${await listening(8700) ? 'listening' : 'closed'}`)
  console.log(`api 127.0.0.1:8710: ${await listening(8710) ? 'listening' : 'closed'}`)
  console.log(`audit 127.0.0.1:8711: ${await listening(8711) ? 'listening' : 'closed'}`)
  console.log(`log: ${logFile}`)
}

async function setMode(mode) {
  start()
  const token = ensureSecret('control.token')
  for (let attempt = 0; attempt < 20; attempt += 1) {
    if (await listening(8710)) break
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  const response = await fetch('http://127.0.0.1:8710/api/v1/platform/control/mode', {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-syncora-local-control': token, host: '127.0.0.1:8710' },
    body: JSON.stringify({ mode }),
  })
  if (!response.ok) {
    console.error(`Could not set mode ${mode}: ${response.status}`)
    process.exit(1)
  }
}

function rollback() {
  const current = join(dir, 'current.txt')
  const previous = join(dir, 'previous.txt')
  if (!existsSync(previous)) {
    console.error('No previous local release pointer exists.')
    process.exit(1)
  }
  const sha = readFileSync(previous, 'utf8').trim()
  if (!existsSync(join(dir, 'releases', sha, 'dist', 'index.html'))) {
    console.error('The previous release files are missing. The database was not changed.')
    process.exit(1)
  }
  writeFileSync(current, sha)
  console.log(`Serving local release ${sha} again. Database records were not restored.`)
}

const command = process.argv[2] || 'status'
if (command === 'start') start()
else if (command === 'stop') stop()
else if (command === 'restart') { stop(); start() }
else if (command === 'status') await status()
else if (command === 'local') {
  await setMode('local')
  console.log('External host names are refused. The database was not reset.')
} else if (command === 'external') {
  await setMode('private')
  console.log('Private external access is enabled. Public access still requires the admin confirmation. DNS was not changed.')
} else if (command === 'rollback') rollback()
else {
  console.error('Use start, stop, restart, status, local, external, or rollback')
  process.exit(1)
}
