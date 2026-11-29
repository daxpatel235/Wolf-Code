import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// The build goes to ../Web, which main.py loads (pywebview serves it over its local HTTP server).
export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  resolve: {
    // Direct path into Monaco's ESM sources (its package "exports" map can't resolve .css files).
    alias: { 'monaco-esm': fileURLToPath(new URL('./node_modules/monaco-editor/esm/vs', import.meta.url)) },
  },
  build: {
    outDir: '../Web',
    emptyOutDir: true,
    chunkSizeWarningLimit: 6000, // Monaco is large and is bundled so the app works offline
    target: 'es2022',
  },
  worker: { format: 'es' },
  server: { port: 5173 },
});
