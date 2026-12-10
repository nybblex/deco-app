/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";

// La api de compose.dev.yml (DECO_API_PORT, default 8000). Mismo proxy para `pnpm dev` y
// `pnpm preview` (lo usa el e2e).
const apiTarget = `http://localhost:${process.env.DECO_API_PORT ?? "8000"}`;
const proxy = { "/api": { target: apiTarget, changeOrigin: false } };

export default defineConfig({
  // Todo vive bajo /console (en los droplets, Caddy manda /console* al contenedor web).
  base: "/console/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, strictPort: true, proxy },
  preview: { port: 4173, strictPort: true, proxy },
  // Una sola app chica: un bundle (~180 kB gzip) está bien; el aviso de Vite es a partir de 500 kB.
  build: { sourcemap: true, chunkSizeWarningLimit: 800 },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
});
