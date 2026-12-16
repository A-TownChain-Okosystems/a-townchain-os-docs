import { defineConfig } from "vite";

export default defineConfig({
  plugins: [],
  server: {
    port: 3000,
    open: true,
  },
  build: {
    target: "es2022",
    outDir: "dist",
    sourcemap: true,
  },
  test: {
    // Der Root-Workspace besitzt keine eigene Browser-Suite. Die ausfuehrbare
    // Suite liegt in aistudio/ und wird dort mit eigener vitest-Konfiguration
    // (environment jsdom, globals) gefahren; der Hub-Gate ruft beide Projekte
    // getrennt auf.
    include: ["tests/**/*.{test,spec}.{ts,tsx,js,jsx}"],
    // Nicht vitest-faehig unter diesem Projekt: Hardhat/Mocha-Tests unter wiki/
    // und der Archiv-Mirror unter docs/archive/. aistudio/ wird ausgeschlossen,
    // weil die dortigen Komponententests ohne jsdom nicht laufen.
    exclude: ["**/node_modules/**", "**/dist/**", "aistudio/**", "docs/archive/**", "wiki/**"],
  },
});
