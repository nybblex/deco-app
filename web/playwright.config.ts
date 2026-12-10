/**
 * e2e contra el stack local: compose.dev.yml (postgres + migrate + api + S3 local + Hatchet +
 * worker, para las fotos del catálogo) + el build de la console servido con `vite preview`
 * (/console, con proxy de /api a la api). Ver web/README.md.
 *
 *   ../scripts/dev-hatchet-token.sh
 *   docker compose -f ../compose.dev.yml --profile hatchet --profile worker up -d --build --wait api worker s3
 *   docker compose -f ../compose.dev.yml run --rm s3-init
 *   pnpm e2e
 */
import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  timeout: 30_000,
  use: {
    baseURL: `http://localhost:${PORT}/console/`,
    trace: "retain-on-failure",
    locale: "es-SV",
  },
  projects: [
    { name: "mobile", use: { ...devices["Pixel 7"] } },
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
  ],
  webServer: {
    command: "pnpm build && pnpm preview",
    url: `http://localhost:${PORT}/console/`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
