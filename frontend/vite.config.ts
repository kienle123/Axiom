import { defineConfig } from 'vite';
import { fileURLToPath } from 'node:url';
export default defineConfig({
  root: fileURLToPath(new URL('.', import.meta.url)),
  server: { proxy: { '/api': process.env.AXIOM_DEV_API_URL || 'http://127.0.0.1:8000' } },
  build: { outDir: 'dist', emptyOutDir: true, rollupOptions: {output: {manualChunks(id) {
    if (id.includes('/katex/')) return 'math';
    if (id.includes('/@xyflow/')) return 'graph';
  }}} },
});
