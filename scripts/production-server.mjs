import { createServer } from 'node:http'
import { request as httpRequest } from 'node:http'
import { createReadStream, existsSync, readFileSync, statSync } from 'node:fs'
import { extname, join, normalize } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const port = 8700
const apiPort = 8710
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.ico': 'image/x-icon', '.woff2': 'font/woff2' }

function localHost(value) {
  const name = String(value || '').split(':')[0].toLowerCase()
  return name === 'localhost' || name === '127.0.0.1' || name === '::1'
}

function currentDist() {
  const pointer = join(root, 'runtime', 'production', 'current.txt')
  if (!existsSync(pointer)) return ''
  const sha = readFileSync(pointer, 'utf8').trim()
  const dist = join(root, 'runtime', 'production', 'releases', sha, 'dist')
  return existsSync(dist) ? dist : ''
}

function send(response, status, body) {
  response.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'referrer-policy': 'no-referrer' })
  response.end(body)
}

const server = createServer((incoming, response) => {
  if (!localHost(incoming.headers.host)) {
    send(response, 403, '<p>Syncora local production accepts only localhost.</p>')
    return
  }
  if (incoming.url.startsWith('/api/')) {
    const proxy = httpRequest({
      hostname: '127.0.0.1',
      port: apiPort,
      path: incoming.url,
      method: incoming.method,
      headers: { ...incoming.headers, host: incoming.headers.host },
    }, (upstream) => {
      response.writeHead(upstream.statusCode || 502, upstream.headers)
      upstream.pipe(response)
    })
    proxy.on('error', () => send(response, 502, '<p>The local production API is not running.</p>'))
    incoming.pipe(proxy)
    return
  }
  const dist = currentDist()
  if (!dist) {
    send(response, 503, '<p>No local production release has been published. From the repository run <code>npm run production:publish</code>.</p>')
    return
  }
  const url = new URL(incoming.url, 'http://127.0.0.1')
  const relative = normalize(decodeURIComponent(url.pathname)).replace(/^(\.\.[/\\])+/, '')
  let file = join(dist, relative)
  if (!file.startsWith(dist)) {
    send(response, 404, '<p>Not found.</p>')
    return
  }
  if (!existsSync(file) || statSync(file).isDirectory()) file = join(dist, 'index.html')
  response.writeHead(200, { 'content-type': types[extname(file)] || 'application/octet-stream', 'referrer-policy': 'no-referrer', 'cache-control': 'no-cache' })
  createReadStream(file).pipe(response)
})

server.on('upgrade', (incoming, socket, head) => {
  if (!localHost(incoming.headers.host) || !incoming.url.startsWith('/api/')) {
    socket.destroy()
    return
  }
  const proxy = httpRequest({ hostname: '127.0.0.1', port: apiPort, path: incoming.url, method: incoming.method, headers: incoming.headers })
  proxy.on('upgrade', (upstreamResponse, upstream, upstreamHead) => {
    const headers = Object.entries(upstreamResponse.headers).flatMap(([key, value]) => (Array.isArray(value) ? value.map((item) => [key, item]) : [[key, value]]))
    socket.write(`HTTP/1.1 ${upstreamResponse.statusCode} ${upstreamResponse.statusMessage}\r\n${headers.map(([key, value]) => `${key}: ${value}`).join('\r\n')}\r\n\r\n`)
    if (upstreamHead?.length) socket.write(upstreamHead)
    if (head?.length) upstream.write(head)
    upstream.pipe(socket)
    socket.pipe(upstream)
  })
  proxy.on('error', () => socket.destroy())
  proxy.end()
})

server.listen(port, '127.0.0.1', () => {
  console.log(`Syncora local production http://127.0.0.1:${port}`)
})
