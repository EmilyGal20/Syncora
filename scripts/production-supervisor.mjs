import { spawn } from 'node:child_process'
import { createWriteStream, existsSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const dir = join(root, 'runtime', 'production')
mkdirSync(dir, { recursive: true })
const log = createWriteStream(join(dir, 'production.log'), { flags: 'a' })
const children = []

function python() {
  const win = join(root, '.venv', 'Scripts', 'python.exe')
  return existsSync(win) ? win : 'python'
}

function launch(command, args) {
  const child = spawn(command, args, { cwd: root, env: process.env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
  child.stdout.pipe(log)
  child.stderr.pipe(log)
  children.push(child)
  child.on('exit', (code) => log.write(`${command} exited ${code}\n`))
  return child
}

launch(python(), ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8710'])
launch('dotnet', ['run', '--project', 'apps/services/Syncora.Audit/Syncora.Audit.csproj', '--', '--urls', 'http://127.0.0.1:8711'])
launch(process.execPath, [join(root, 'scripts', 'production-server.mjs')])

function stop() {
  for (const child of children) {
    if (process.platform === 'win32') spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'])
    else child.kill('SIGTERM')
  }
  setTimeout(() => process.exit(0), 500)
}

process.on('SIGINT', stop)
process.on('SIGTERM', stop)
log.write(`local production supervisor ${process.pid}\n`)
