import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 5173/5174 are often taken by other projects; this one lives on 5188.
export default defineConfig({
  plugins: [react()],
  server: { port: 5188, strictPort: true },
  build: { chunkSizeWarningLimit: 800 },
});
