import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'

export default defineConfig(({ command, mode }) => {
  const isElectron = process.env.ELECTRON === 'true'

  const getPackageName = (id) => {
    const normalizedId = id.replace(/\\/g, '/')
    const nodeModulesIndex = normalizedId.lastIndexOf('/node_modules/')
    if (nodeModulesIndex === -1) {
      return null
    }

    const packagePath = normalizedId.slice(nodeModulesIndex + '/node_modules/'.length)
    const segments = packagePath.split('/')
    if (!segments.length) {
      return null
    }

    if (segments[0].startsWith('@') && segments.length > 1) {
      return `${segments[0]}/${segments[1]}`
    }

    return segments[0]
  }

  return {
    plugins: [vue()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src')
      }
    },
    css: {
      preprocessorOptions: {
        less: {
          javascriptEnabled: true,
        },
      },
    },
    base: isElectron ? './' : '/',
    server: {
      port: 5090,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:7000',
          changeOrigin: true,
          ws: true
        }
      }
    },
    build: {
      outDir: 'dist',
      minify: 'terser', // 生产环境压缩
      rollupOptions: {
        external: isElectron ? ['electron'] : [],
        output: {
          manualChunks(id) {
            const packageName = getPackageName(id)
            if (!packageName) {
              return
            }

            if (
              packageName === 'vue'
              || packageName === 'vue-router'
              || packageName === 'pinia'
              || packageName.startsWith('@vue/')
            ) {
              return 'vendor-vue'
            }

            if (packageName === 'ant-design-vue') {
              return 'vendor-ant-vue'
            }

            if (packageName === '@ant-design/icons-vue') {
              return 'vendor-ant-icons'
            }

            if (
              packageName.startsWith('rc-')
              || packageName === 'dayjs'
              || packageName === 'async-validator'
              || packageName === '@babel/runtime'
              || packageName === '@ant-design/colors'
              || packageName === '@ant-design/fast-color'
              || packageName === '@ant-design/icons-svg'
              || packageName === '@ctrl/tinycolor'
              || packageName === 'vue-types'
              || packageName === 'lodash-es'
              || packageName === 'scroll-into-view-if-needed'
              || packageName === 'compute-scroll-into-view'
              || packageName === 'dom-align'
              || packageName === 'throttle-debounce'
              || packageName === 'stylis'
            ) {
              return 'vendor-ant-deps'
            }

            if (packageName === 'echarts' || packageName === 'zrender') {
              return 'vendor-echarts'
            }

            if (packageName === 'leaflet') {
              return 'vendor-map'
            }

            if (packageName === 'axios' || packageName === 'follow-redirects') {
              return 'vendor-http'
            }

            return 'vendor-misc'
          }
        }
      }
    },
    // define: {
    //   __VUE_PROD_DEVTOOLS__: false // 生产环境禁用 Vue devtools
    // }
  }
})
