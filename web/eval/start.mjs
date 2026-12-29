// Some builds of Node, Ubuntu's among them, can't read TypeScript. Vite can.
import { runnerImport } from 'vite'

await runnerImport(new URL('./run.ts', import.meta.url).pathname, { configFile: false, logLevel: 'error' })
