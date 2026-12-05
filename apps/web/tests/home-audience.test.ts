import assert from "node:assert/strict";
import test from "node:test";
import {
  analysisScopeText,
  homeAudience,
  liveHomeQuery,
  liveScopeName,
} from "../lib/home-audience";

const SCOPE = "2f0c7a52-3c1e-4d0b-9a57-2f8e6b1d4c90";

test("a member always gets the live Home and a forged enterprise changes nothing", () => {
  for (const raw of [undefined, SCOPE, "unassigned", "nonsense", [SCOPE]])
    assert.deepEqual(homeAudience("enterprise_member", raw), {
      kind: "live",
      enterprise: undefined,
    });
});

test("an admin without a usable scope keeps the dataset Home", () => {
  for (const raw of [undefined, "", "all", "not-a-uuid", [SCOPE, SCOPE]])
    assert.deepEqual(homeAudience("platform_admin", raw), { kind: "dataset" });
});

test("an admin with a valid scope gets the live Home for it", () => {
  assert.deepEqual(homeAudience("platform_admin", SCOPE.toUpperCase()), {
    kind: "live",
    enterprise: SCOPE,
  });
  assert.deepEqual(homeAudience("platform_admin", "unassigned"), {
    kind: "live",
    enterprise: "unassigned",
  });
});

test("the model and unlabelled parameters are read only as single plain values", () => {
  assert.deepEqual(liveHomeQuery({ model: "alpha" }), {
    model: "alpha",
    unlabelled: false,
  });
  assert.deepEqual(liveHomeQuery({ model: ["a", "b"] }), {
    model: undefined,
    unlabelled: false,
  });
  assert.deepEqual(liveHomeQuery({ unlabelled: "1", model: "alpha" }), {
    model: "alpha",
    unlabelled: true,
  });
  // Only the exact flag value counts; anything else is not a request for the group.
  for (const value of ["0", "true", "", ["1", "1"]])
    assert.equal(liveHomeQuery({ unlabelled: value }).unlabelled, false);
});

test("the scope name is the member's enterprise, or an admin's choice by name when it is known", () => {
  const choices = [{ enterprise_id: SCOPE, name: "Acme" }];
  assert.equal(
    liveScopeName({
      enterprise: undefined,
      memberEnterpriseName: "Acme Inc",
      choices: null,
    }),
    "Acme Inc",
  );
  assert.equal(
    liveScopeName({
      enterprise: undefined,
      memberEnterpriseName: undefined,
      choices: null,
    }),
    "Your enterprise",
  );
  assert.equal(
    liveScopeName({
      enterprise: SCOPE,
      memberEnterpriseName: undefined,
      choices,
    }),
    "Acme",
  );
  // An unreadable or incomplete list never hides which scope is applied.
  assert.equal(
    liveScopeName({
      enterprise: SCOPE,
      memberEnterpriseName: undefined,
      choices: null,
    }),
    `Enterprise ${SCOPE}`,
  );
  assert.equal(
    liveScopeName({
      enterprise: "unassigned",
      memberEnterpriseName: undefined,
      choices,
    }),
    "Unassigned runs",
  );
});

test("the Analysis subtitle names whose runs it covers, every enterprise only for an admin", () => {
  const choices = [{ enterprise_id: SCOPE, name: "Acme" }];
  const text = (
    role: "platform_admin" | "enterprise_member",
    enterprise: string | undefined,
    memberEnterpriseName?: string,
  ) => analysisScopeText({ role, enterprise, memberEnterpriseName, choices });
  assert.equal(text("platform_admin", undefined), "every enterprise's runs");
  assert.equal(text("platform_admin", "unassigned"), "the unassigned runs");
  assert.equal(text("platform_admin", SCOPE), "the runs of Acme");
  assert.equal(
    analysisScopeText({
      role: "platform_admin",
      enterprise: SCOPE,
      memberEnterpriseName: undefined,
      choices: null,
    }),
    `the runs of enterprise ${SCOPE}`,
  );
  // A member is never described as reading every enterprise.
  assert.equal(
    text("enterprise_member", undefined, "Review Co"),
    "the runs of Review Co",
  );
  assert.equal(text("enterprise_member", undefined), "your enterprise's runs");
});
