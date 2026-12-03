import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { open } from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import type { Session } from "./session-core";

// The Python SDK wheel the Settings SDK tab offers, and the check that comes before any byte of
// it is served. `make sdk-wheel` writes `<dir>/agentwatch_sdk-<version>-py3-none-any.whl` and
// `<dir>/manifest.json` (scripts/build_sdk_wheel.py). The manifest is trusted only as far as the
// bytes agree with it: every read hashes the file once and returns those same bytes, so the
// bytes checked are the bytes served. The SHA-256 is an integrity check against a stale or
// damaged file, not a signature: whoever can write the directory can write both files.

/** The same pattern the build script enforces; a bare name, so it cannot hold a separator. */
export const SDK_WHEEL_FILENAME =
  /^agentwatch_sdk-[0-9A-Za-z.+!_-]+-py3-none-any\.whl$/;

const MANIFEST_FILENAME = "manifest.json";
const MAX_MANIFEST_BYTES = 16 * 1024;
/** Far above the real wheel (tens of kilobytes); bounds what one request may read into memory. */
export const MAX_WHEEL_BYTES = 32 * 1024 * 1024;
const DEFAULT_RELATIVE_DIRECTORY = "../../dist/sdk";

/** Read fields are text for display only, so they are bounded and free of control characters. */
const displayText = (maxLength: number) =>
  z
    .string()
    .min(1)
    .max(maxLength)
    .regex(/^[\x21-\x7e]+(?: [\x21-\x7e]+)*$/);

const manifestSchema = z.object({
  // Any string here: a name that fails the pattern is an integrity failure, not a malformed file.
  filename: z.string().max(512),
  version: z
    .string()
    .min(1)
    .max(64)
    .regex(/^[0-9A-Za-z.+!_-]+$/),
  sha256: z.string().regex(/^[0-9a-f]{64}$/),
  size_bytes: z.number().int().nonnegative().safe(),
  requires_python: displayText(64),
  // Opaque: a commit, `unknown`, or a commit ending in `-dirty`. Never parsed.
  built_from_commit: displayText(100),
});

export type SdkWheelFailureKind = "not_built" | "integrity" | "unreadable";

export type SdkWheelResult =
  | {
      ok: true;
      filename: string;
      version: string;
      /** Lowercase hex, equal to the SHA-256 of `bytes`. */
      sha256: string;
      sizeBytes: number;
      /** The wheel's own `Requires-Python`, as the build recorded it. */
      requiresPython: string;
      builtFromCommit: string;
      bytes: Uint8Array;
    }
  | {
      ok: false;
      kind: SdkWheelFailureKind;
      /** For anyone signed in: what is wrong and who to ask. */
      message: string;
      /** How an operator fixes it; for platform admins only, since a member cannot act on it. */
      operatorHint: string | null;
    };

const FAILURES = {
  not_built:
    "The SDK package has not been built on this server. Ask your administrator.",
  integrity:
    "The SDK package on this server does not match its manifest, so it is not offered. Ask your administrator to rebuild it.",
  unreadable:
    "The SDK package on this server could not be read. Ask your administrator to check it.",
} as const satisfies Record<SdkWheelFailureKind, string>;

const OPERATOR_HINTS: Partial<Record<SdkWheelFailureKind, string>> = {
  not_built:
    "An operator builds it with `make sdk-wheel`; see docs/enterprise-accounts.md.",
};

const fail = (kind: SdkWheelFailureKind): SdkWheelResult => ({
  ok: false,
  kind,
  message: FAILURES[kind],
  operatorHint: OPERATOR_HINTS[kind] ?? null,
});

const errorCode = (error: unknown) =>
  typeof error === "object" && error !== null && "code" in error
    ? String((error as { code: unknown }).code)
    : "";

/** `AGENTWATCH_SDK_DIR`, else `../../dist/sdk` from the web app's directory. */
export function sdkWheelDirectory(
  env: Readonly<Record<string, string | undefined>>,
  cwd: string,
): string {
  return path.resolve(
    cwd,
    env.AGENTWATCH_SDK_DIR?.trim() || DEFAULT_RELATIVE_DIRECTORY,
  );
}

type ReadOutcome =
  | { kind: "read"; bytes: Buffer }
  | { kind: "absent" | "not_regular" | "too_large" | "changed" | "error" };

/**
 * Reads one regular file of at most `maxBytes` through a single descriptor, never following a
 * symlink in the last path component. `expectedSize` (when given) must equal the file's size
 * before it is read and the number of bytes actually read.
 */
async function readRegularFile(
  file: string,
  maxBytes: number,
  expectedSize?: number,
): Promise<ReadOutcome> {
  let handle;
  try {
    handle = await open(file, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0));
  } catch (error) {
    const code = errorCode(error);
    if (code === "ENOENT" || code === "ENOTDIR") return { kind: "absent" };
    if (code === "ELOOP") return { kind: "not_regular" };
    return { kind: "error" };
  }
  try {
    const stat = await handle.stat();
    if (!stat.isFile()) return { kind: "not_regular" };
    if (stat.size > maxBytes) return { kind: "too_large" };
    if (expectedSize !== undefined && stat.size !== expectedSize)
      return { kind: "changed" };
    const bytes = await handle.readFile();
    // The file grew or shrank between the stat and the read.
    if (bytes.length !== stat.size) return { kind: "changed" };
    return { kind: "read", bytes };
  } catch {
    return { kind: "error" };
  } finally {
    await handle.close().catch(() => undefined);
  }
}

/**
 * Reads the manifest and the wheel it names from `directory`, and checks the wheel's size and
 * SHA-256 against the manifest. On success `bytes` are the bytes that were hashed.
 *
 * `not_built`: no directory or manifest. `unreadable`: the manifest is unparseable, oversized or
 * not the expected shape, or the wheel cannot be opened. `integrity`: the manifest parses but the
 * wheel is absent, is not a plain file, or differs in size or hash, or the manifest names a file
 * that is not a bare wheel filename. The wheel path is `directory` plus a name that matched the
 * pattern above, so it cannot leave the directory.
 */
export async function readSdkWheel(directory: string): Promise<SdkWheelResult> {
  const manifestFile = await readRegularFile(
    path.join(directory, MANIFEST_FILENAME),
    MAX_MANIFEST_BYTES,
  );
  if (manifestFile.kind === "absent") return fail("not_built");
  if (manifestFile.kind !== "read") return fail("unreadable");

  let parsed: unknown;
  try {
    parsed = JSON.parse(manifestFile.bytes.toString("utf8"));
  } catch {
    return fail("unreadable");
  }
  const manifest = manifestSchema.safeParse(parsed);
  if (!manifest.success) return fail("unreadable");
  const { filename, size_bytes: sizeBytes } = manifest.data;
  if (!SDK_WHEEL_FILENAME.test(filename)) return fail("integrity");
  if (sizeBytes > MAX_WHEEL_BYTES) return fail("integrity");

  const wheel = await readRegularFile(
    path.join(directory, filename),
    MAX_WHEEL_BYTES,
    sizeBytes,
  );
  if (wheel.kind === "error") return fail("unreadable");
  if (wheel.kind !== "read") return fail("integrity");
  const sha256 = createHash("sha256").update(wheel.bytes).digest("hex");
  if (sha256 !== manifest.data.sha256) return fail("integrity");

  return {
    ok: true,
    filename,
    version: manifest.data.version,
    sha256,
    sizeBytes,
    requiresPython: manifest.data.requires_python,
    builtFromCommit: manifest.data.built_from_commit,
    bytes: wheel.bytes,
  };
}

const NO_STORE = { "Cache-Control": "no-store" };

/**
 * The handler of `GET /api/sdk/wheel`, for `guardedRoute("session", ...)`. It takes no input
 * from the request: the file is whatever the verified manifest names. Failures are JSON, never
 * a body that could be mistaken for the wheel, and 503 because the server cannot provide it.
 * Only a platform admin's failure body carries the operator hint.
 */
export function createSdkWheelHandler(read: () => Promise<SdkWheelResult>) {
  return async (
    _request: Request,
    _context: unknown,
    session: Pick<Session, "user">,
  ): Promise<Response> => {
    const result = await read();
    if (!result.ok)
      return Response.json(
        {
          error: result.message,
          kind: result.kind,
          ...(session.user.role === "platform_admin" &&
            result.operatorHint !== null && {
              operatorHint: result.operatorHint,
            }),
        },
        { status: 503, headers: NO_STORE },
      );
    return new Response(new Uint8Array(result.bytes), {
      headers: {
        "Content-Type": "application/octet-stream",
        // The name matched SDK_WHEEL_FILENAME, so it holds no quote, separator or control byte.
        "Content-Disposition": `attachment; filename="${result.filename}"`,
        "Content-Length": String(result.bytes.length),
        "X-Content-SHA256": result.sha256,
        "X-Content-Type-Options": "nosniff",
        ...NO_STORE,
      },
    });
  };
}
