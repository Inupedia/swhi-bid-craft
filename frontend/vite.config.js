import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// https://vite.dev/config/
const port = Number(process.env.BIDCRAFT_FRONTEND_PORT || 5180)
const target = 'http://127.0.0.1:' + (process.env.BIDCRAFT_BACKEND_PORT || 8000)

export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    // 固定端口（默认 Vite 的 5173 常被其他本地服务占用），冲突时直接报错不静默换端口
    port,
    strictPort: true,
    cors: false,
    hmr: {
      // HMR 的 websocket 走与页面相同的端口，保证经代理访问时热更新也能生效
      clientPort: port,
    },
    proxy: {
      // 后端 API 代理，避免开发期跨域
      '/api': {
        target,
        changeOrigin: false,
      },
      '/uploads': {
        target,
        changeOrigin: false,
      },
    },
  },
})
