// Some builds of Node, Ubuntu's among them, can't read TypeScript. Vite can.
import { fileURLToPath } from 'node:url'
import { runnerImport } from 'vite'

await runnerImport(fileURLToPath(new URL('./run.ts', import.meta.url)), { configFile: false, logLevel: 'error' })
