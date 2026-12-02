import assert from "node:assert/strict";
import test from "node:test";
import { accountDetails, summarizeAccount } from "../lib/account-summary";
import { LOCAL_DEV_SESSION, type Session } from "../lib/session-core";

const MEMBER: Session = {
  token: "t",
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

test("a member sees their email, enterprise and role", () => {
  assert.deepEqual(summarizeAccount(MEMBER, { canSignOut: true }), {
    email: "member@example.test",
    scope: "Acme",
    roleLabel: "Member",
    canSignOut: true,
  });
});

test("a platform admin belongs to no enterprise and the local session cannot sign out", () => {
  const summary = summarizeAccount(LOCAL_DEV_SESSION, { canSignOut: false });
  assert.equal(summary.scope, "All enterprises");
  assert.equal(summary.roleLabel, "Platform admin");
  assert.equal(summary.canSignOut, false);
});

test("the Settings account section lists email, role and the enterprise with its status", () => {
  assert.deepEqual(accountDetails(MEMBER), {
    email: "member@example.test",
    roleLabel: "Member",
    enterpriseName: "Acme",
    enterpriseStatus: "active",
  });
  assert.deepEqual(accountDetails(LOCAL_DEV_SESSION), {
    email: "local-development@agentwatch.invalid",
    roleLabel: "Platform admin",
    enterpriseName: null,
    enterpriseStatus: null,
  });
});
