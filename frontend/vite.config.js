import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const target = process.env.SERVERHUB_DEV_TARGET || 'http://127.0.0.1:8090'
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api/v1/serverhub/': { target },
      '/koko/ws/terminal/': { target, ws: true },
    },
  },
})
