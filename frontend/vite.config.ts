/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';

import { defineConfig } from 'vite';

// https://vite.dev/config/
export default defineConfig({
  build: {
    // Keep every font and asset as a real `/assets/` file so CSP `font-src 'self'` never blocks
    // small `.woff2` unicode-range subsets inlined as `data:` URIs.
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        codeSplitting: {
          // Every page needs React and the router, and they change less often than the app, so a
          // chunk of their own stays cached across releases.
          groups: [
            {
              name: 'react',
              test: /[\\/]node_modules[\\/](react|react-dom|react-router|scheduler)[\\/]/,
            },
          ],
        },
      },
    },
  },
  plugins: [react(), tailwindcss()],
  test: { setupFiles: ['./src/test-setup.ts'] },
  server: {
    // The API answers on the page's own origin, as in production, so its session cookie works
    // without cross-origin requests.
    proxy: { '/api': 'http://localhost:8400' },
  },
});
