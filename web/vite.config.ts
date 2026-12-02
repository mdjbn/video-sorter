import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// base 用 './'：同一份产物既要能直连端口（http://nas:18610/、桌面端、手机 App），
// 也要能挂在 fnOS 统一网关的 /app/<包名>/ 下。相对 base 在两种位置都能算对资源路径
// （路由都是 /、/manage 这种一级路径，不存在相对路径算歪的情况）。
export default defineConfig({
  base: './',
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:8080', changeOrigin: true } },
  },
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 1200 },
})
