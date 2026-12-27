import { defineConfig, type Plugin } from "vite";
import vue from "@vitejs/plugin-vue";
import tailwindcss from "@tailwindcss/vite";
import { installMockMiddleware } from "../../mock/vite-plugin";

const VUE_APP_BASE_URL = process.env.VUE_APP_BASE_URL || "";
const MOCK_ENABLED = process.env.DRYCC_MOCK !== "0";

function mockService(): Plugin {
  return {
    name: "drycc-passport-mock-service",
    apply: "serve",
    configureServer(server) {
      if (MOCK_ENABLED) installMockMiddleware(server.middlewares);
    },
    configurePreviewServer(server) {
      if (MOCK_ENABLED) installMockMiddleware(server.middlewares);
    },
  };
}

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [vue(), tailwindcss(), mockService()],
  build: {
    minify: true,
    chunkSizeWarningLimit: 3000,
  },
  server: {
    allowedHosts: true,
    ...(MOCK_ENABLED ? {} : {
      proxy: {
        "/orgs": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true },
        "/user": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true },
        "/auth": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true },
        "/oauth": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true },
        "/assets": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true },
        "/settings": { target: VUE_APP_BASE_URL, changeOrigin: false, xfwd: true }
      },
    }),
  },
  preview: {
    allowedHosts: true,
  },
  define: {
    "process.env.VUE_APP_BASE_URL": JSON.stringify(MOCK_ENABLED ? "" : VUE_APP_BASE_URL),
  },
});
