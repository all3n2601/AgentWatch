import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  ENVIRONMENT_COMMANDS,
  EXAMPLE_FILENAME,
  EXAMPLE_MODEL,
  EXAMPLE_SOURCE,
  installCommands,
  RUN_COMMAND,
} from "../lib/sdk-snippets";

const EXAMPLE = fileURLToPath(
  new URL(
    "../../../packages/sdk-python/examples/record_run.py",
    import.meta.url,
  ),
);

test("the example shown in Settings is the example file, byte for byte", () => {
  assert.equal(
    EXAMPLE_SOURCE,
    readFileSync(EXAMPLE, "utf8"),
    "lib/sdk-snippets.ts has drifted from packages/sdk-python/examples/record_run.py",
  );
});

test("the first-run commands name what the example actually reads and accepts", () => {
  const source = readFileSync(EXAMPLE, "utf8");
  assert.ok(EXAMPLE.endsWith(`/${EXAMPLE_FILENAME}`));
  assert.match(source, /AGENTWATCH_API_URL/);
  assert.match(source, /AGENTWATCH_API_KEY/);
  assert.match(source, /"--model"/);
  assert.match(ENVIRONMENT_COMMANDS, /^export AGENTWATCH_API_URL=/m);
  assert.match(ENVIRONMENT_COMMANDS, /^export AGENTWATCH_API_KEY=/m);
  assert.equal(
    RUN_COMMAND,
    `python ${EXAMPLE_FILENAME} --model ${EXAMPLE_MODEL}`,
  );
  // Placeholders only: a real-looking key must never be in a shipped snippet.
  assert.match(ENVIRONMENT_COMMANDS, /aw_live_\.\.\.$/);
});

test("the install commands use the wheel file name from the manifest", () => {
  assert.deepEqual(installCommands("agentwatch_sdk-0.1.0-py3-none-any.whl"), {
    pip: "pip install ./agentwatch_sdk-0.1.0-py3-none-any.whl",
    uv: "uv pip install ./agentwatch_sdk-0.1.0-py3-none-any.whl",
  });
});

test("a file name with a character a shell treats as syntax is quoted", () => {
  const { pip } = installCommands("agentwatch_sdk-1!2.0-py3-none-any.whl");
  assert.equal(pip, "pip install './agentwatch_sdk-1!2.0-py3-none-any.whl'");
});
