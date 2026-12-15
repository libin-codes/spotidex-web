import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const SW_VERSION_PLACEHOLDER = "__SPOTIDEX_SW_VERSION__";

function collectFilesSorted(rootDir: string, currentDir = rootDir): string[] {
  const results: string[] = [];
  for (const entry of readdirSync(currentDir, { withFileTypes: true })) {
    const fullPath = path.join(currentDir, entry.name);
    if (entry.isDirectory()) {
      results.push(...collectFilesSorted(rootDir, fullPath));
    } else if (entry.isFile()) {
      const relPath = path.relative(rootDir, fullPath).split(path.sep).join("/");
      results.push(relPath);
    }
  }
  results.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  return results;
}

export function stampServiceWorkerVersion(outDir: string): string | null {
  const swPath = path.join(outDir, "sw.js");
  if (!existsSync(swPath)) {
    return null;
  }

  const swTemplate = readFileSync(swPath, "utf-8");
  if (!swTemplate.includes(SW_VERSION_PLACEHOLDER)) {
    throw new Error(
      `Expected ${SW_VERSION_PLACEHOLDER} placeholder in ${swPath}`
    );
  }

  const hash = createHash("sha256");
  for (const relPath of collectFilesSorted(outDir)) {
    hash.update(relPath);
    hash.update("\0");
    hash.update(readFileSync(path.join(outDir, relPath)));
    hash.update("\0");
  }

  const version = hash.digest("hex").slice(0, 12);
  const stamped = swTemplate.replaceAll(SW_VERSION_PLACEHOLDER, version);
  writeFileSync(swPath, stamped, "utf-8");
  return version;
}

function spotidexSwVersionPlugin(): Plugin {
  let outDir = "";

  return {
    name: "spotidex-sw-version",
    apply: "build",
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir);
    },
    closeBundle() {
      stampServiceWorkerVersion(outDir);
    },
  };
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss(), spotidexSwVersionPlugin()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    allowedHosts: true,
    proxy: {
      "/api": {
        target: process.env.VITE_PROXY_TARGET ?? "http://localhost:8000",
        rewrite: (path) => path.replace(/^\/api/, ""),
        ws: true,
      },
    },
  },
});
