import { writeFile } from 'node:fs/promises'
import process from 'node:process'

let api
try {
  api = new URL(process.env.SMARTLOCKER_PUBLIC_API_ORIGIN?.trim() ?? '')
  const privateHost = /^(localhost|.*\.localhost|127\.|0\.|\[::1\]|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)/i
  if (api.protocol !== 'https:' || api.username || api.password || api.pathname !== '/' || api.search || api.hash
    || !api.hostname.includes('.') || privateHost.test(api.hostname)) {
    throw new Error('Se requiere un origen HTTPS público.')
  }
} catch {
  console.error('Configura SMARTLOCKER_PUBLIC_API_ORIGIN con el origen HTTPS público de FastAPI, sin /api/v1.')
  process.exit(1)
}

if (!process.argv.includes('--check')) {
  await writeFile(new URL('../dist/_redirects', import.meta.url), [
    `/api/* ${api.origin}/api/:splat 200`,
    '/* /index.html 200',
    '',
  ].join('\n'))
}
