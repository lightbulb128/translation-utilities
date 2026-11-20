import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

export default defineConfig(({ command }) => {
  let serverDefaults: { port: number; devPort: number } | undefined
  if (command === 'serve') {
    const localPython = fileURLToPath(new URL('../.venv/Scripts/python.exe', import.meta.url))
    const python = existsSync(localPython) ? localPython : 'python'
    // Only public server defaults cross into Node; the private config stays in Python.
    serverDefaults = JSON.parse(execFileSync(python, ['-m', 'app.config', '--server'], {
      cwd: fileURLToPath(new URL('../backend/', import.meta.url)),
      encoding: 'utf8',
    }))
  }
  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: serverDefaults?.devPort,
      proxy: serverDefaults ? {
        '/api': process.env.VITE_API_TARGET ?? `http://127.0.0.1:${serverDefaults.port}`,
      } : undefined,
    },
    build: {
      outDir: 'dist',
    },
  }
})
