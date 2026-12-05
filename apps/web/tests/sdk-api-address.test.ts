import assert from "node:assert/strict";
import test from "node:test";
import {
  configuredSdkApiAddress,
  createSdkApiAddressReader,
  MAX_SDK_API_URL_CHARACTERS,
  parseSdkApiAddress,
  SDK_API_URL_VARIABLE,
} from "../lib/sdk-api-address";

test("a plain http or https address is accepted without a trailing slash", () => {
  for (const [raw, expected] of [
    ["https://agentwatch.example.com", "https://agentwatch.example.com"],
    ["https://agentwatch.example.com/", "https://agentwatch.example.com"],
    ["  http://10.0.0.5:8090  ", "http://10.0.0.5:8090"],
    [
      "https://gateway.example.com/agentwatch/api/",
      "https://gateway.example.com/agentwatch/api",
    ],
    ["http://[::1]:8090", "http://[::1]:8090"],
  ] as const) {
    assert.deepEqual(
      parseSdkApiAddress(raw),
      { address: expected, invalid: false },
      raw,
    );
  }
});

test("unset and empty values are not an error", () => {
  for (const raw of [undefined, "", "   "]) {
    assert.deepEqual(parseSdkApiAddress(raw), {
      address: null,
      invalid: false,
    });
  }
});

test("anything that could carry a credential or break out of a shell command is refused", () => {
  const refused = [
    "ftp://agentwatch.example.com",
    "javascript:alert(1)",
    "agentwatch.example.com",
    "https://user:secret@agentwatch.example.com",
    "https://user@agentwatch.example.com",
    "https://agentwatch.example.com?token=abc",
    "https://agentwatch.example.com/?",
    "https://agentwatch.example.com#fragment",
    "https://agentwatch.example.com/a b",
    "https://agentwatch.example.com;rm -rf ~",
    "https://agentwatch.example.com/$(id)",
    "https://agentwatch.example.com/`id`",
    "https://agentwatch.example.com\nexport X=1",
    "https://agentwatch.example.com:99999",
    "https://",
    `https://${"a".repeat(MAX_SDK_API_URL_CHARACTERS)}.example.com`,
  ];
  for (const raw of refused) {
    assert.deepEqual(
      parseSdkApiAddress(raw),
      { address: null, invalid: true },
      raw,
    );
  }
});

test("a refused value is ignored with one warning that never repeats the value", () => {
  const logged: string[] = [];
  const read = createSdkApiAddressReader((message) => logged.push(message));
  const secret = "https://user:hunter2@agentwatch.example.com";
  assert.equal(read(secret), null);
  assert.equal(read(secret), null);
  assert.equal(read("https://ok.example.com"), "https://ok.example.com");
  assert.equal(logged.length, 1);
  assert.ok(logged[0].includes(SDK_API_URL_VARIABLE));
  assert.ok(!logged[0].includes("hunter2"));
});

test("the configured address comes from the named variable only", () => {
  assert.equal(
    configuredSdkApiAddress({
      [SDK_API_URL_VARIABLE]: "https://sdk.example.com",
    }),
    "https://sdk.example.com",
  );
  // The web server's own worker address is not offered to members.
  assert.equal(
    configuredSdkApiAddress({
      AGENTWATCH_API_URL: "http://worker.internal:8090",
    }),
    null,
  );
});
