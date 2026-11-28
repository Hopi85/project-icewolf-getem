import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Die gebaute Fassung liegt im Python-Paket; pywebview liefert sie über seinen lokalen Server aus.
export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: { outDir: "../getem/web", emptyOutDir: true },
  server: { port: 5173, strictPort: true },
});
