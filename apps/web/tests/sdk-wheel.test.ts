import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  mkdirSync,
  mkdtempSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test, { afterEach } from "node:test";
import {
  createSdkWheelHandler,
  MAX_WHEEL_BYTES,
  readSdkWheel,
  SDK_WHEEL_FILENAME,
  sdkWheelDirectory,
} from "../lib/sdk-wheel-core";
import { createRouteGuard } from "../lib/route-guard-core";
import { AccountSuspendedError, type Session } from "../lib/session-core";

const FILENAME = "agentwatch_sdk-0.1.0-py3-none-any.whl";
const WHEEL_BYTES = Buffer.from("PK\u0003\u0004 not a real wheel, test bytes");
const sha256 = (bytes: Uint8Array) =>
  createHash("sha256").update(bytes).digest("hex");

const MANIFEST = {
  filename: FILENAME,
  version: "0.1.0",
  sha256: sha256(WHEEL_BYTES),
  size_bytes: WHEEL_BYTES.length,
  requires_python: "<3.15,>=3.13",
  built_from_commit: "0123456789abcdef0123456789abcdef01234567-dirty",
};

const directories: string[] = [];
afterEach(() => {
  for (const directory of directories.splice(0))
    rmSync(directory, { recursive: true, force: true });
});

function sdkDirectory(
  manifest: Record<string, unknown> | string | null = MANIFEST,
  wheel: Uint8Array | null = WHEEL_BYTES,
  wheelName = FILENAME,
): string {
  const directory = mkdtempSync(path.join(tmpdir(), "aw-sdk-"));
  directories.push(directory);
  if (wheel) writeFileSync(path.join(directory, wheelName), wheel);
  if (manifest !== null)
    writeFileSync(
      path.join(directory, "manifest.json"),
      typeof manifest === "string" ? manifest : JSON.stringify(manifest),
    );
  return directory;
}

test("a directory holding a wheel and a matching manifest is ready", async () => {
  const result = await readSdkWheel(sdkDirectory());
  assert.ok(result.ok);
  assert.equal(result.filename, FILENAME);
  assert.equal(result.version, "0.1.0");
  assert.equal(result.sha256, MANIFEST.sha256);
  assert.equal(result.sizeBytes, WHEEL_BYTES.length);
  assert.equal(result.requiresPython, "<3.15,>=3.13");
  assert.equal(result.builtFromCommit, MANIFEST.built_from_commit);
  assert.deepEqual(Buffer.from(result.bytes), WHEEL_BYTES);
});

test("the build commit is an opaque label, not a sha", async () => {
  for (const commit of ["unknown", "abc-dirty"]) {
    const result = await readSdkWheel(
      sdkDirectory({ ...MANIFEST, built_from_commit: commit }),
    );
    assert.ok(result.ok, commit);
    assert.equal(result.builtFromCommit, commit);
  }
});

test("a missing directory or manifest means the package was not built", async () => {
  const missingDirectory = await readSdkWheel(
    path.join(tmpdir(), "aw-sdk-does-not-exist-0"),
  );
  assert.deepEqual(
    [missingDirectory.ok, !missingDirectory.ok && missingDirectory.kind],
    [false, "not_built"],
  );
  const noManifest = await readSdkWheel(sdkDirectory(null));
  assert.ok(!noManifest.ok);
  assert.equal(noManifest.kind, "not_built");
  // A member is told who to ask; how the package gets built is kept for operators.
  assert.match(noManifest.message, /Ask your administrator\.$/);
  assert.doesNotMatch(noManifest.message, /make sdk-wheel|docs\//);
  assert.match(
    noManifest.operatorHint ?? "",
    /`make sdk-wheel`.*docs\/enterprise-accounts\.md/,
  );
});

test("an unparseable manifest or one of the wrong shape is unreadable", async () => {
  const bad: (Record<string, unknown> | string)[] = [
    "{not json",
    "[]",
    "null",
    "",
    {},
    { ...MANIFEST, size_bytes: "14051" },
    { ...MANIFEST, size_bytes: -1 },
    { ...MANIFEST, size_bytes: 1.5 },
    { ...MANIFEST, sha256: "ABC" },
    { ...MANIFEST, sha256: "z".repeat(64) },
    { ...MANIFEST, version: 1 },
    { ...MANIFEST, version: "1.0\n<script>" },
    { ...MANIFEST, requires_python: "" },
    { ...MANIFEST, requires_python: "x".repeat(200) },
    { ...MANIFEST, built_from_commit: "a\nb" },
    { ...MANIFEST, filename: undefined },
    { ...MANIFEST, filename: 7 },
  ];
  for (const manifest of bad) {
    const result = await readSdkWheel(sdkDirectory(manifest));
    assert.ok(!result.ok, JSON.stringify(manifest));
    assert.equal(result.kind, "unreadable", JSON.stringify(manifest));
  }
});

test("a manifest that is a directory or too large is unreadable, not a crash", async () => {
  const directory = sdkDirectory(null);
  mkdirSync(path.join(directory, "manifest.json"));
  const result = await readSdkWheel(directory);
  assert.ok(!result.ok);
  assert.equal(result.kind, "unreadable");
  const huge = await readSdkWheel(
    sdkDirectory(JSON.stringify({ ...MANIFEST, pad: "x".repeat(100_000) })),
  );
  assert.ok(!huge.ok);
  assert.equal(huge.kind, "unreadable");
});

test("a filename that is not exactly the wheel pattern is an integrity failure", async () => {
  const names = [
    "../x.whl",
    "../../etc/passwd",
    "/etc/passwd",
    "sub/agentwatch_sdk-0.1.0-py3-none-any.whl",
    "agentwatch_sdk-0.1.0-py3-none-any.whl/",
    "agentwatch_sdk-0.1.0-py3-none-any.whl\n",
    "agentwatch_sdk-0.1.0-py3-none-any.whl\0",
    "agentwatch_sdk-0.1.0-py3-none-any.whl.exe",
    "agentwatch_sdk-0.1.0-cp313-cp313-macosx_11_0_arm64.whl",
    "other-0.1.0-py3-none-any.whl",
    'agentwatch_sdk-0.1"0-py3-none-any.whl',
    "agentwatch_sdk--py3-none-any.whl",
    "..\\agentwatch_sdk-0.1.0-py3-none-any.whl",
    "",
  ];
  for (const filename of names) {
    const directory = sdkDirectory({ ...MANIFEST, filename });
    const result = await readSdkWheel(directory);
    assert.ok(!result.ok, JSON.stringify(filename));
    assert.equal(result.kind, "integrity", JSON.stringify(filename));
  }
});

test("the filename pattern is the one the build script uses", () => {
  assert.ok(SDK_WHEEL_FILENAME.test(FILENAME));
  assert.ok(
    SDK_WHEEL_FILENAME.test(
      "agentwatch_sdk-1.2.3+local.1!x_y-py3-none-any.whl",
    ),
  );
  assert.ok(!SDK_WHEEL_FILENAME.test("agentwatch_sdk-1.0-py3-none-any.whl\n"));
});

test("a manifest naming a file outside the directory never reads it", async () => {
  // The traversal target exists and its hash is the manifest's, so only confinement refuses it.
  const parent = sdkDirectory(null, WHEEL_BYTES);
  const inner = path.join(parent, "dist");
  mkdirSync(inner);
  writeFileSync(
    path.join(inner, "manifest.json"),
    JSON.stringify({ ...MANIFEST, filename: `../${FILENAME}` }),
  );
  const result = await readSdkWheel(inner);
  assert.ok(!result.ok);
  assert.equal(result.kind, "integrity");
});

test("a symlink in place of the wheel is refused", async () => {
  const directory = sdkDirectory(MANIFEST, null);
  const target = sdkDirectory(null, WHEEL_BYTES, "real.whl");
  symlinkSync(path.join(target, "real.whl"), path.join(directory, FILENAME));
  const result = await readSdkWheel(directory);
  assert.ok(!result.ok);
  assert.equal(result.kind, "integrity");
});

test("a changed, truncated, extended or missing wheel is an integrity failure", async () => {
  const flipped = Buffer.from(WHEEL_BYTES);
  flipped[0] ^= 0xff;
  const cases: [string, Uint8Array | null][] = [
    ["same size, different bytes", flipped],
    ["truncated", WHEEL_BYTES.subarray(0, WHEEL_BYTES.length - 1)],
    ["extended", Buffer.concat([WHEEL_BYTES, Buffer.from("x")])],
    ["empty", Buffer.alloc(0)],
    ["missing", null],
  ];
  for (const [name, wheel] of cases) {
    const result = await readSdkWheel(sdkDirectory(MANIFEST, wheel));
    assert.ok(!result.ok, name);
    assert.equal(result.kind, "integrity", name);
  }
});

test("a hash mismatch alone is refused even when the size matches", async () => {
  const result = await readSdkWheel(
    sdkDirectory({ ...MANIFEST, sha256: "0".repeat(64) }),
  );
  assert.ok(!result.ok);
  assert.equal(result.kind, "integrity");
});

test("a manifest claiming an oversized wheel is refused before reading it", async () => {
  const result = await readSdkWheel(
    sdkDirectory({ ...MANIFEST, size_bytes: MAX_WHEEL_BYTES + 1 }),
  );
  assert.ok(!result.ok);
  assert.equal(result.kind, "integrity");
});

test("failure messages are actionable and do not reveal paths or hashes", async () => {
  const directory = sdkDirectory({ ...MANIFEST, sha256: "1".repeat(64) });
  const cases = [
    await readSdkWheel(directory),
    await readSdkWheel(path.join(tmpdir(), "aw-sdk-does-not-exist-1")),
    await readSdkWheel(sdkDirectory("{bad")),
  ];
  for (const result of cases) {
    assert.ok(!result.ok);
    assert.ok(result.message.length > 20);
    assert.ok(!result.message.includes(directory));
    assert.ok(!result.message.includes("1".repeat(64)));
    assert.ok(!result.message.includes(tmpdir()));
  }
});

test("the directory comes from AGENTWATCH_SDK_DIR, else ../../dist/sdk from the web app", () => {
  assert.equal(
    sdkWheelDirectory({ AGENTWATCH_SDK_DIR: "/srv/sdk" }, "/repo/apps/web"),
    "/srv/sdk",
  );
  assert.equal(
    sdkWheelDirectory({}, "/repo/apps/web"),
    path.resolve("/repo/apps/web", "../../dist/sdk"),
  );
  assert.equal(
    sdkWheelDirectory({ AGENTWATCH_SDK_DIR: "  " }, "/repo/apps/web"),
    path.resolve("/repo/apps/web", "../../dist/sdk"),
  );
  assert.equal(
    sdkWheelDirectory({ AGENTWATCH_SDK_DIR: "rel/sdk" }, "/repo/apps/web"),
    path.resolve("/repo/apps/web", "rel/sdk"),
  );
});

// The route: the shared guard around the handler the route file builds.

const MEMBER: Session = {
  token: "member-token",
  user: {
    user_id: "22222222-2222-4222-8222-222222222222",
    email: "member@example.test",
    role: "enterprise_member",
    status: "active",
  },
  enterprise: {
    enterprise_id: "33333333-3333-4333-8333-333333333333",
    name: "Acme",
    status: "active",
  },
};
const ADMIN: Session = {
  token: "admin-token",
  user: {
    user_id: "11111111-1111-4111-8111-111111111111",
    email: "admin@example.test",
    role: "platform_admin",
    status: "active",
  },
  enterprise: null,
};

function route(getSession: () => Promise<Session | null>, directory: string) {
  const read = async () => readSdkWheel(directory);
  return createRouteGuard({ getSession })(
    "session",
    createSdkWheelHandler(read),
  );
}
const REQUEST = new Request("http://web.test/api/sdk/wheel");

test("without a session the route answers 401 JSON and reads nothing", async () => {
  let reads = 0;
  const guarded = createRouteGuard({ getSession: async () => null })(
    "session",
    createSdkWheelHandler(async () => {
      reads += 1;
      return readSdkWheel(sdkDirectory());
    }),
  );
  const response = await guarded(REQUEST, {});
  assert.equal(response.status, 401);
  assert.match(response.headers.get("content-type") ?? "", /json/);
  assert.equal(
    ((await response.json()) as { kind: string }).kind,
    "unauthenticated",
  );
  assert.equal(reads, 0);
});

test("a suspended account is refused with 403 JSON", async () => {
  const guarded = route(async () => {
    throw new AccountSuspendedError();
  }, sdkDirectory());
  const response = await guarded(REQUEST, {});
  assert.equal(response.status, 403);
  assert.equal(((await response.json()) as { kind: string }).kind, "suspended");
});

test("a member and a platform admin receive the exact wheel bytes and headers", async () => {
  for (const session of [MEMBER, ADMIN]) {
    const response = await route(async () => session, sdkDirectory())(
      REQUEST,
      {},
    );
    assert.equal(response.status, 200);
    assert.equal(
      response.headers.get("content-type"),
      "application/octet-stream",
    );
    assert.equal(
      response.headers.get("content-disposition"),
      `attachment; filename="${FILENAME}"`,
    );
    assert.equal(response.headers.get("x-content-sha256"), MANIFEST.sha256);
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(response.headers.get("x-content-type-options"), "nosniff");
    assert.equal(
      response.headers.get("content-length"),
      String(WHEEL_BYTES.length),
    );
    const body = Buffer.from(await response.arrayBuffer());
    assert.deepEqual(body, WHEEL_BYTES);
    assert.equal(sha256(body), response.headers.get("x-content-sha256"));
  }
});

test("query input and extra headers have no effect on what is served", async () => {
  const guarded = route(async () => MEMBER, sdkDirectory());
  const request = new Request(
    "http://web.test/api/sdk/wheel?filename=../../etc/passwd&dir=/etc&sha256=0",
    { headers: { "x-filename": "../../x", range: "bytes=1-3" } },
  );
  const response = await guarded(request, {});
  assert.equal(response.status, 200);
  assert.deepEqual(Buffer.from(await response.arrayBuffer()), WHEEL_BYTES);
});

test("a failed integrity check answers 503 JSON and leaks no wheel bytes", async () => {
  const tampered = Buffer.from(WHEEL_BYTES);
  tampered[3] ^= 0xff;
  const response = await route(
    async () => MEMBER,
    sdkDirectory(MANIFEST, tampered),
  )(REQUEST, {});
  assert.equal(response.status, 503);
  assert.match(response.headers.get("content-type") ?? "", /json/);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("content-disposition"), null);
  assert.equal(response.headers.get("x-content-sha256"), null);
  const text = await response.text();
  const body = JSON.parse(text) as { error: string; kind: string };
  assert.equal(body.kind, "integrity");
  assert.ok(body.error.length > 20);
  assert.ok(!text.includes(tampered.toString("latin1")));
  assert.ok(!text.includes(MANIFEST.sha256));
});

test("not built and unreadable answer 503 with their own kind", async () => {
  const notBuilt = await route(async () => MEMBER, sdkDirectory(null))(
    REQUEST,
    {},
  );
  assert.equal(notBuilt.status, 503);
  assert.equal(((await notBuilt.json()) as { kind: string }).kind, "not_built");
  const unreadable = await route(async () => MEMBER, sdkDirectory("{bad"))(
    REQUEST,
    {},
  );
  assert.equal(unreadable.status, 503);
  assert.equal(
    ((await unreadable.json()) as { kind: string }).kind,
    "unreadable",
  );
});

test("only a platform admin's not-built answer carries the operator hint", async () => {
  type Body = { error: string; kind: string; operatorHint?: string };
  const member = (await (
    await route(async () => MEMBER, sdkDirectory(null))(REQUEST, {})
  ).json()) as Body;
  assert.equal(member.kind, "not_built");
  assert.match(member.error, /Ask your administrator/);
  assert.equal(member.operatorHint, undefined);
  assert.doesNotMatch(JSON.stringify(member), /make sdk-wheel/);

  const admin = (await (
    await route(async () => ADMIN, sdkDirectory(null))(REQUEST, {})
  ).json()) as Body;
  assert.equal(admin.error, member.error);
  assert.match(admin.operatorHint ?? "", /`make sdk-wheel`/);
});
