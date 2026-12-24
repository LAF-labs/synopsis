import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const server = process.env.SYNOPSIS_SERVER ?? "http://127.0.0.1:8800";

export default defineConfig({
  plugins: [react()],
  // The page's security policy only allows files from the server itself, so nothing is inlined as data.
  build: { assetsInlineLimit: 0, target: "es2022" },
  server: { proxy: { "/api": { target: server, ws: true } } },
});
