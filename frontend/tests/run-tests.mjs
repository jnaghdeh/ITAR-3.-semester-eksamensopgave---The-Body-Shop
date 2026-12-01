/**
 * Zero-dependency frontend test runner using Vite's bundled `esbuild` + Node's built-in `node:test`.
 * Compiles TypeScript/TSX modules into a temporary directory under `node_modules/.cache`
 * (so Node ESM resolves `react` and other local packages cleanly), executes `node --test`,
 * and removes the temporary directory on exit.
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const cacheRoot = path.join(__dirname, "..", "node_modules", ".cache");
fs.mkdirSync(cacheRoot, { recursive: true });
const tempDir = fs.mkdtempSync(path.join(cacheRoot, "bodyshift-fe-tests-"));

try {
  const testFiles = fs
    .readdirSync(__dirname)
    .filter((name) => name.endsWith(".test.mjs"))
    .sort()
    .map((name) => path.join(__dirname, name));

  if (testFiles.length === 0) {
    console.error("No frontend *.test.mjs files found.");
    process.exit(1);
  }

  await build({
    entryPoints: testFiles,
    bundle: true,
    platform: "node",
    format: "esm",
    packages: "external",
    jsx: "automatic",
    outdir: tempDir,
    outExtension: { ".js": ".mjs" },
  });

  const builtFiles = fs
    .readdirSync(tempDir)
    .filter((name) => name.endsWith(".mjs"))
    .sort()
    .map((name) => path.join(tempDir, name));

  const result = spawnSync(process.execPath, ["--test", ...builtFiles], {
    stdio: "inherit",
  });

  process.exit(result.status ?? 1);
} finally {
  fs.rmSync(tempDir, { recursive: true, force: true });
}
