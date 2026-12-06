import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', '')
  const proxy = {
    '/api': { target: env.SMARTLOCKER_API_TARGET || 'http://127.0.0.1:8001' },
  }
  return { plugins: [react()], server: { port: 5173, proxy }, preview: { proxy } }
})

