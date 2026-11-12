// The page's build (vite build -> dist/, which the page's server serves), its development server
// (npm run dev, on 127.0.0.1 alone) and its tests (vitest, in jsdom; no browser is downloaded).
//
// Development: the dev server forwards /api and the manifest to a page's server on this machine
// (PDA_PAGE_DEV_TARGET, by default the dev override's 127.0.0.1:7403, ports.page_dev) and, when
// PDA_DEV_LOGIN is set, adds the identity header the page's sidecar would set. That stands in for
// the sidecar on your own machine, for development only; the real page is reached through the
// sidecar alone (web/README.md).
import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

const target = process.env.PDA_PAGE_DEV_TARGET || 'http://127.0.0.1:7403';
const login = process.env.PDA_DEV_LOGIN;
const forward = {
  target,
  changeOrigin: false,
  headers: login ? { 'Tailscale-User-Login': login } : {},
};

export default defineConfig({
  plugins: [svelte()],
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, assetsInlineLimit: 0 },
  server: {
    host: '127.0.0.1',
    port: Number(process.env.PDA_PAGE_VITE_PORT || 7404), // ports.page_vite
    strictPort: true,
    proxy: { '/api': forward, '/manifest.webmanifest': forward },
  },
  // The tests run the components in jsdom, so Svelte's browser build is the one to resolve.
  resolve: process.env.VITEST ? { conditions: ['browser'] } : undefined,
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.js'],
  },
});
