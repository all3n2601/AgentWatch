import assert from "node:assert/strict";
import test from "node:test";
import {
  enterpriseScopeFor,
  enterpriseScopeOptions,
  isMalformedEnterpriseScope,
  parseEnterpriseScope,
  UNASSIGNED_SCOPE,
} from "../lib/enterprise-scope";

const ENTERPRISE = "33333333-3333-4333-8333-333333333333";

test("a canonical enterprise UUID and `unassigned` are accepted", () => {
  assert.equal(parseEnterpriseScope(ENTERPRISE), ENTERPRISE);
  assert.equal(parseEnterpriseScope("unassigned"), UNASSIGNED_SCOPE);
});

test("an uppercase UUID is normalised to the worker's lowercase form", () => {
  assert.equal(parseEnterpriseScope(ENTERPRISE.toUpperCase()), ENTERPRISE);
});

test("anything else is rejected rather than guessed at", () => {
  for (const raw of [
    undefined,
    null,
    "",
    " ",
    "all",
    "UNASSIGNED",
    "unassigned ",
    ` ${ENTERPRISE}`,
    `${ENTERPRISE}\n`,
    `{${ENTERPRISE}}`,
    `urn:uuid:${ENTERPRISE}`,
    ENTERPRISE.replaceAll("-", ""),
    ENTERPRISE.slice(0, -1),
    `${ENTERPRISE}0`,
    "1' OR '1'='1",
    "'; DROP TABLE live_runs; --",
    "../../etc/passwd",
    "%00",
    ["unassigned"],
    [ENTERPRISE, ENTERPRISE],
  ] as const)
    assert.equal(
      parseEnterpriseScope(raw as string | null | undefined),
      undefined,
      JSON.stringify(raw),
    );
});

test("a present but unusable value is reported as malformed, an absent one is not", () => {
  assert.equal(isMalformedEnterpriseScope(undefined), false);
  assert.equal(isMalformedEnterpriseScope(null), false);
  assert.equal(isMalformedEnterpriseScope(""), false);
  assert.equal(isMalformedEnterpriseScope(ENTERPRISE), false);
  assert.equal(isMalformedEnterpriseScope("unassigned"), false);
  assert.equal(isMalformedEnterpriseScope("1' OR '1'='1"), true);
});

test("only a platform admin's scope is applied; a member's value is dropped", () => {
  assert.equal(enterpriseScopeFor("platform_admin", ENTERPRISE), ENTERPRISE);
  assert.equal(enterpriseScopeFor("platform_admin", "nope"), undefined);
  assert.equal(enterpriseScopeFor("enterprise_member", ENTERPRISE), undefined);
  assert.equal(
    enterpriseScopeFor("enterprise_member", "unassigned"),
    undefined,
  );
});

test("the selector lists every enterprise by name and marks suspended ones", () => {
  const options = enterpriseScopeOptions([
    { enterprise_id: ENTERPRISE, name: "Acme", status: "active" },
    {
      enterprise_id: "44444444-4444-4444-8444-444444444444",
      name: "Globex",
      status: "suspended",
    },
  ]);
  assert.deepEqual(options, [
    { value: "all", label: "All enterprises" },
    { value: "unassigned", label: "Unassigned runs" },
    { value: ENTERPRISE, label: "Acme" },
    {
      value: "44444444-4444-4444-8444-444444444444",
      label: "Globex (suspended)",
    },
  ]);
});

test("a scope missing from the loaded list is still shown rather than hidden", () => {
  const options = enterpriseScopeOptions([], ENTERPRISE);
  assert.ok(
    options.some(
      (option) =>
        option.value === ENTERPRISE && option.label.includes(ENTERPRISE),
    ),
  );
  assert.equal(
    enterpriseScopeOptions(null, undefined).length,
    2,
    "an unavailable list still offers all and unassigned",
  );
});
