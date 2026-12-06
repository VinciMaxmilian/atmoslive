import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: {
    // Os chunks acima de 500 kB são os do visualizador 3D, carregados só
    // quando alguém abre um modelo: three.js (~600 kB) e o leitor de IFC
    // (web-ifc com WASM, ~3,6 MB, ADR 0010). O limite documenta esses casos
    // conhecidos; um chunk novo maior que isso ainda avisa.
    chunkSizeWarningLimit: 4000,
  },
  server: {
    proxy: {
      // Os arquivos não têm rota estática: o download é autenticado,
      // via /api/documentos/arquivos/{id}/download.
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
        // O backend restringe o cookie de refresh a Path=/auth; atrás do
        // proxy o navegador chama /api/auth/refresh, e sem esta tradução o
        // cookie nunca seria enviado — a sessão cairia ao fim do access token.
        cookiePathRewrite: { '/auth': '/api/auth' },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './vitest.setup.js',
    include: ['src/**/*.{test,spec}.{js,jsx}'],
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{js,jsx}'],
    },
  },
})
