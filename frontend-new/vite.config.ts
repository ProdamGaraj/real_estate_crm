import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1', // Принудительно используем IPv4
    port: 5173,
  },
  build: {
    // Современные браузеры: меньше работы при сборке и меньше кода в ответе
    target: 'es2022',
    // Подсчёт размера в gzip ничего не меняет в сборке, а на 14 тысячах
    // модулей заметно её удлиняет. Сжатием занимается nginx
    reportCompressedSize: false,
    rollupOptions: {
      output: {
        // Крупные сторонние библиотеки — в отдельные файлы. Они меняются
        // только при обновлении зависимостей, поэтому после выкладки новой
        // версии CRM браузер берёт их из кеша и скачивает лишь наш код.
        // Разделы приложения разъезжаются по файлам сами: в App.tsx они
        // подключены через lazy()
        manualChunks: {
          'vendor-react': ['react', 'react-dom', 'react-router-dom'],
          'vendor-mui-datagrid': ['@mui/x-data-grid'],
          'vendor-mui-charts': ['@mui/x-charts'],
          'vendor-mui-pickers': ['@mui/x-date-pickers'],
        },
      },
    },
  },
})
