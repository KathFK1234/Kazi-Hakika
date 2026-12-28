/// <reference types="vitest/config" />
import { readdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { promisify } from 'node:util'
import { brotliCompress, gzip } from 'node:zlib'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

// FastAPI fills these from APP_NAME/APP_TAGLINE when it serves the build.
// The dev server has no FastAPI in front of index.html, so fill in defaults.
function devPlaceholders(): Plugin {
  return {
    name: 'kazi-dev-placeholders',
    apply: 'serve',
    transformIndexHtml: (html) =>
      html
        .replaceAll('__APP_NAME__', 'Kazi Hakika')
        .replaceAll('__APP_TAGLINE__', 'verified roles, tracked your way.'),
  }
}

// As app/main.py does: the sign-in return page has an address of its own.
function devCallback(): Plugin {
  return {
    name: 'kazi-dev-callback',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((request, _response, next) => {
        request.url = request.url?.replace(/^\/aiconnect\/callback(?=$|\?)/, '/aiconnect/callback.html')
        next()
      })
    },
  }
}

// Without this the browser learns of the font only after the styles, and the
// text is drawn twice. The one file every page needs; the rest load on demand.
function preloadFont(): Plugin {
  return {
    name: 'kazi-preload-font',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(_html, { bundle, path }) {
        if (path !== '/index.html') return
        const font = Object.keys(bundle ?? {}).find((file) => /-latin-wght-normal-.*\.woff2$/.test(file))
        if (!font) throw new Error('The Latin font file is missing from the build')
        return [
          {
            tag: 'link',
            attrs: { rel: 'preload', href: `/${font}`, as: 'font', type: 'font/woff2', crossorigin: true },
            injectTo: 'head',
          },
        ]
      },
    },
  }
}

// Scripts and styles are packed once, here, as hard as it goes: the server only
// picks the file a browser can read (PackedAssets in app/main.py).
function packAssets(): Plugin {
  const pack = { br: promisify(brotliCompress), gz: promisify(gzip) }
  return {
    name: 'kazi-pack-assets',
    apply: 'build',
    async writeBundle({ dir }) {
      const assets = join(dir ?? '', 'assets')
      const names = (await readdir(assets)).filter((name) => /\.(js|css|svg)$/.test(name))
      await Promise.all(
        names.map(async (name) => {
          const file = await readFile(join(assets, name))
          await writeFile(join(assets, `${name}.br`), await pack.br(file))
          await writeFile(join(assets, `${name}.gz`), await pack.gz(file))
        }),
      )
    },
  }
}

// The build goes straight into the FastAPI package, which serves it.
export default defineConfig({
  plugins: [react(), devPlaceholders(), devCallback(), preloadFont(), packAssets()],
  build: {
    outDir: '../app/static',
    emptyOutDir: true,
    sourcemap: false,
    rolldownOptions: { input: ['index.html', 'aiconnect/callback.html'] },
    // Two pages would share it as one more file to fetch; browsers without
    // modulepreload just load the same files a moment later.
    modulePreload: { polyfill: false },
    // Never inline fonts as data: URIs; CSP font-src 'self' would block them.
    assetsInlineLimit: (file) => (file.endsWith('.woff2') || file.endsWith('.woff') ? false : undefined),
  },
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
  test: {
    // Stylesheets load as empty in tests unless named here.
    css: { include: [/styles\.css/] },
    // Users are in Kenya (UTC+3): run as they do, so a UTC date where a
    // local one belongs shows up between midnight and 03:00.
    env: { TZ: 'Africa/Nairobi' },
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    // A busy machine (or CI runner) needs longer than the 5 s default.
    testTimeout: 30_000,
    // A browser-like page per worker is heavy: leave the machine some room.
    maxWorkers: 3,
    restoreMocks: true,
    unstubGlobals: true,
  },
})
