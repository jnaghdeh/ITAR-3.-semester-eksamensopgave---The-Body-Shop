/**
 * Frontend unit & regression tests for Phase 29 / Batch 33 (T170–T172):
 * - T170: IndstillingerPage auto-renews stale PushManager subscriptions when server
 *   VAPID public key changes, explicitly registers `/sw.js`, surfaces clear Danish
 *   error diagnostics (including iOS home-screen guidance), and provides a
 *   "Send test-notifikation" button calling `POST /api/v1/notifications/test-push`.
 * - T170: Service Worker (`public/sw.js`) sets `renotify: true` and handles
 *   `pushsubscriptionchange` renewal.
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const candidateRoots = [
  path.resolve(process.cwd(), "src"),
  path.resolve(process.cwd(), "frontend", "src"),
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "src"),
];
const frontendSrcRoot = candidateRoots.find((dir) => fs.existsSync(dir));
if (!frontendSrcRoot) {
  throw new Error(
    `Could not locate frontend/src from: ${candidateRoots.join(", ")}`
  );
}
const frontendPublicRoot = path.resolve(frontendSrcRoot, "..", "public");

function readSrc(relPath) {
  return fs.readFileSync(path.join(frontendSrcRoot, relPath), "utf8");
}

function readPublic(relPath) {
  return fs.readFileSync(path.join(frontendPublicRoot, relPath), "utf8");
}

test("T170: API client & types expose POST /notifications/test-push", () => {
  const typesSrc = readSrc("api/types.ts");
  assert.match(typesSrc, /export interface TestPushResponse/);
  assert.match(typesSrc, /delivered_count:\s*number/);
  assert.match(typesSrc, /errors_da:\s*string\[\]/);

  const clientSrc = readSrc("api/client.ts");
  assert.match(clientSrc, /export function sendTestPushNotification\(\)/);
  assert.match(clientSrc, /apiPost<TestPushResponse>\("\/notifications\/test-push"\)/);
});

test("T170: IndstillingerPage renews stale VAPID PushManager subscriptions and offers test push button", () => {
  const pageSrc = readSrc("pages/IndstillingerPage.tsx");

  // Always fetches server VAPID key and compares existing applicationServerKey
  assert.match(pageSrc, /subscription\.options\?\.applicationServerKey/);
  assert.match(pageSrc, /existingKey !== vapid_public_key/);
  assert.match(pageSrc, /await subscription\.unsubscribe\(\)/);

  // Explicit SW registration before awaiting serviceWorker.ready
  assert.match(pageSrc, /navigator\.serviceWorker\.getRegistration\("\/"\)/);
  assert.match(pageSrc, /navigator\.serviceWorker\.register\("\/sw\.js"\)/);

  // Explicit Danish iOS PWA guidance & error alert feedback
  assert.match(pageSrc, /Føj til hjemmeskærm/);
  assert.match(pageSrc, /pushErrorDetails/);
  assert.match(pageSrc, /Send test-notifikation/);
  assert.match(pageSrc, /sendTestPushNotification\(\)/);
});

test("T170: Service Worker enables renotify and handles pushsubscriptionchange", () => {
  const swSrc = readPublic("sw.js");
  assert.match(swSrc, /renotify:\s*true/);
  assert.match(swSrc, /addEventListener\("pushsubscriptionchange"/);
  assert.match(swSrc, /\/api\/v1\/notifications\/push-subscriptions/);
});
