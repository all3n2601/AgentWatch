import assert from "node:assert/strict";
import test from "node:test";
import {
  inviteUrl,
  resetUrl,
  resolveLinkOrigin,
  PUBLIC_URL_VARIABLE,
} from "../lib/admin-links";

const TOKEN = "abc_DEF-123.~ +/?#&=";

test("invite and reset links are an origin, a fixed path and the encoded token", () => {
  assert.equal(
    inviteUrl("https://agentwatch.example.com", "tok-1"),
    "https://agentwatch.example.com/accept-invite?token=tok-1",
  );
  assert.equal(
    resetUrl("https://agentwatch.example.com", "tok-1"),
    "https://agentwatch.example.com/reset-password?token=tok-1",
  );
});

test("a token with reserved characters is percent-encoded and round-trips", () => {
  const link = new URL(inviteUrl("https://a.example", TOKEN));
  assert.equal(link.pathname, "/accept-invite");
  assert.equal(link.searchParams.get("token"), TOKEN);
  assert.equal(link.hash, "");
  assert.equal([...link.searchParams.keys()].length, 1);
});

test("the base is reduced to its origin so a path, query or credentials cannot leak into the link", () => {
  assert.equal(
    resetUrl("https://a.example:8443/some/path/?x=1#frag", "t"),
    "https://a.example:8443/reset-password?token=t",
  );
  assert.throws(() => inviteUrl("not a url", "t"));
  assert.throws(() => inviteUrl("javascript:alert(1)", "t"));
});

const configured = (value: string | undefined, extra = {}) =>
  resolveLinkOrigin({
    configured: value,
    allowRequestOrigin: false,
    host: "evil.example",
    forwardedProto: "http",
    ...extra,
  });

test("the configured public URL wins and a spoofed Host header is never used", () => {
  assert.deepEqual(configured("https://agentwatch.example.com/"), {
    ok: true,
    origin: "https://agentwatch.example.com",
  });
  assert.deepEqual(
    configured("https://agentwatch.example.com", { allowRequestOrigin: true }),
    { ok: true, origin: "https://agentwatch.example.com" },
  );
});

test("without a configured URL, production fails closed and names the variable", () => {
  for (const value of [undefined, "", "   "]) {
    const result = configured(value);
    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.match(result.message, new RegExp(PUBLIC_URL_VARIABLE));
      assert.match(
        result.message,
        /No link was created|No invite|nothing was/i,
      );
    }
  }
});

test("a configured value that is not a plain http(s) origin is rejected", () => {
  for (const value of [
    "agentwatch.example.com",
    "ftp://agentwatch.example.com",
    "https://user:pw@agentwatch.example.com",
    "https://agentwatch.example.com/app",
    "https://agentwatch.example.com?x=1",
    "https://agentwatch.example.com#x",
    "javascript:alert(1)",
  ]) {
    const result = configured(value, { allowRequestOrigin: true });
    assert.equal(result.ok, false, value);
    if (!result.ok)
      assert.match(result.message, new RegExp(PUBLIC_URL_VARIABLE));
  }
});

test("development and off mode use the request's own host and a known scheme", () => {
  const dev = (host: string | null, forwardedProto: string | null) =>
    resolveLinkOrigin({
      configured: undefined,
      allowRequestOrigin: true,
      host,
      forwardedProto,
    });
  assert.deepEqual(dev("localhost:3000", null), {
    ok: true,
    origin: "http://localhost:3000",
  });
  assert.deepEqual(dev("localhost:3000", "https"), {
    ok: true,
    origin: "https://localhost:3000",
  });
  assert.deepEqual(dev("127.0.0.1:3000", "javascript"), {
    ok: true,
    origin: "http://127.0.0.1:3000",
  });
  assert.deepEqual(dev("[::1]:3000", "http"), {
    ok: true,
    origin: "http://[::1]:3000",
  });
});

test("a malformed Host header in the fallback is refused", () => {
  for (const host of [
    null,
    "",
    "evil.example/path",
    "evil.example@good.example",
    "a b",
    "evil.example:abc",
    "http://evil.example",
    "evil.example\r\nX: y",
  ]) {
    const result = resolveLinkOrigin({
      configured: undefined,
      allowRequestOrigin: true,
      host,
      forwardedProto: null,
    });
    assert.equal(result.ok, false, String(host));
  }
});
