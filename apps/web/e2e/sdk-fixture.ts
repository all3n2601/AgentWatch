import { createHash } from "node:crypto";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

// A tiny stand-in for the wheel `make sdk-wheel` builds, for the web server of the auth specs
// only (AGENTWATCH_SDK_DIR in playwright.config.ts). The bytes are not a real wheel: these specs
// check the download route and the Settings tab, not installation (the real wheel is covered by
// the SDK's own tests and the manual check recorded in the PR). The directory is rewritten when
// the config loads and by `restoreSdkFixture`, so a spec that damages it must restore it.

export const SDK_FIXTURE_DIR = path.join(
  os.tmpdir(),
  "agentwatch-e2e-sdk-wheel",
);
/** The AGENTWATCH_SDK_API_URL the auth web server runs with; the tab shows it in the commands. */
export const SDK_E2E_API_ADDRESS = "https://agentwatch-api.sdk-e2e.test:8443";
export const SDK_FIXTURE = {
  filename: "agentwatch_sdk-9.9.9-py3-none-any.whl",
  version: "9.9.9",
  requiresPython: "<3.99,>=3.13",
  builtFromCommit: "e2e-fixture-dirty",
  /** Synthetic bytes with a zip magic number and a recognisable body. */
  bytes: Buffer.concat([
    Buffer.from("PK\x03\x04"),
    Buffer.from("agentwatch e2e fixture, not a real wheel\n".repeat(8)),
  ]),
} as const;
export const SDK_FIXTURE_SHA256 = createHash("sha256")
  .update(SDK_FIXTURE.bytes)
  .digest("hex");

const wheelFile = path.join(SDK_FIXTURE_DIR, SDK_FIXTURE.filename);
const manifestFile = path.join(SDK_FIXTURE_DIR, "manifest.json");

/** Writes the wheel and its manifest, replacing whatever a spec left behind. */
export function restoreSdkFixture() {
  mkdirSync(SDK_FIXTURE_DIR, { recursive: true });
  writeFileSync(wheelFile, SDK_FIXTURE.bytes);
  writeFileSync(
    manifestFile,
    JSON.stringify({
      filename: SDK_FIXTURE.filename,
      version: SDK_FIXTURE.version,
      sha256: SDK_FIXTURE_SHA256,
      size_bytes: SDK_FIXTURE.bytes.length,
      requires_python: SDK_FIXTURE.requiresPython,
      built_from_commit: SDK_FIXTURE.builtFromCommit,
    }),
  );
}

/** Changes one byte of the wheel, so its hash no longer matches the manifest. */
export function tamperSdkFixture() {
  const damaged = Buffer.from(SDK_FIXTURE.bytes);
  damaged[damaged.length - 1] ^= 0xff;
  writeFileSync(wheelFile, damaged);
}

/** Removes the manifest, as on a server where `make sdk-wheel` was never run. */
export function removeSdkManifest() {
  rmSync(manifestFile, { force: true });
}
