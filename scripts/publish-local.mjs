import { spawnSync } from 'node:child_process'
import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const version = process.argv[2]
const title = process.argv[3] || `Local ${version || ''}`.trim()
if (!/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version || '')) {
  console.error('Usage: npm run production:publish -- 0.1.1 "Release title"')
  process.exit(1)
}

function git(...args) {
  const result = spawnSync('git', args, { cwd: root, encoding: 'utf8' })
  if (result.status !== 0) {
    console.error(result.stderr || result.stdout)
    process.exit(result.status || 1)
  }
  return result.stdout.trim()
}

const dirty = git('status', '--porcelain')
if (dirty) {
  console.error('Local release refused. Commit or stash changes first. Uncommitted files are not published.')
  process.exit(1)
}
const sha = git('rev-parse', 'HEAD')
console.log(`Publishing local release ${version} from ${sha}`)

function run(command, args, extra = {}) {
  const result = spawnSync(command, args, { cwd: root, stdio: 'inherit', shell: false, env: { ...process.env, ...extra } })
  if (result.status !== 0) process.exit(result.status || 1)
}

const python = existsSync(join(root, '.venv', 'Scripts', 'python.exe')) ? join(root, '.venv', 'Scripts', 'python.exe') : 'python'
const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'
run(python, ['-m', 'pytest', 'apps/api/tests', '-q'])
run(npm, ['--prefix', 'apps/web', 'test', '--', '--run'])
const stage = join(root, 'runtime', 'production', 'releases', sha, 'dist')
rmSync(stage, { recursive: true, force: true })
mkdirSync(stage, { recursive: true })
run(npm, ['--prefix', 'apps/web', 'run', 'build'], { VITE_API_BASE_URL: '', VITE_API_URL: '', VITE_APP_URL: 'http://127.0.0.1:8700' })
cpSync(join(root, 'apps', 'web', 'dist'), stage, { recursive: true })
const pointer = join(root, 'runtime', 'production', 'current.txt')
if (existsSync(pointer)) writeFileSync(join(root, 'runtime', 'production', 'previous.txt'), readFileSync(pointer))
const databaseFile = join(root, 'runtime', 'production', 'syncora.db')
if (existsSync(databaseFile)) {
  mkdirSync(join(root, 'runtime', 'production', 'backups'), { recursive: true })
  copyFileSync(databaseFile, join(root, 'runtime', 'production', 'backups', `before-${version}.db`))
}
writeFileSync(pointer, sha)
const database = join(root, 'runtime', 'production', 'syncora.db').replace(/\\/g, '/')
run(python, ['-m', 'app.local_release', version, sha, title], {
  PYTHONPATH: join(root, 'apps', 'api'),
  ENVIRONMENT: 'local',
  DATABASE_URL: `sqlite+aiosqlite:///${database}`,
  JWT_SECRET: 'local-release-record-only',
})
console.log(`Local release ${version} is ready at http://127.0.0.1:8700`)
console.log('It is not public. GitHub was not required. Restart is unnecessary if local production is already running.')
