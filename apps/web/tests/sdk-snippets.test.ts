import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  API_ADDRESS_PLACEHOLDER,
  checksumCommands,
  environmentCommands,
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
  const commands = environmentCommands(null);
  assert.match(commands, /^export AGENTWATCH_API_URL=/m);
  assert.match(commands, /^export AGENTWATCH_API_KEY=/m);
  assert.equal(
    RUN_COMMAND,
    `python ${EXAMPLE_FILENAME} --model ${EXAMPLE_MODEL}`,
  );
  // Placeholders only: a real-looking key must never be in a shipped snippet.
  assert.match(commands, /aw_live_\.\.\.$/);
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

test("the API address is the operator's value, or an unmistakable placeholder", () => {
  assert.equal(
    environmentCommands("https://api.acme.test:8443/agentwatch"),
    [
      "export AGENTWATCH_API_URL=https://api.acme.test:8443/agentwatch",
      "export AGENTWATCH_API_KEY=aw_live_...",
    ].join("\n"),
  );
  assert.equal(
    API_ADDRESS_PLACEHOLDER,
    "https://<worker-address-from-your-administrator>",
  );
  assert.match(
    environmentCommands(null),
    /^export AGENTWATCH_API_URL=https:\/\/<worker-address-from-your-administrator>$/m,
  );
  // The example text is not rewritten: only the environment commands carry the address.
  assert.ok(
    !environmentCommands("https://api.acme.test").includes("example.com"),
  );
});

test("checksum commands cover Linux, macOS and PowerShell for the manifest's file name", () => {
  assert.deepEqual(checksumCommands("agentwatch_sdk-0.1.0-py3-none-any.whl"), {
    linux: "sha256sum agentwatch_sdk-0.1.0-py3-none-any.whl",
    macos: "shasum -a 256 agentwatch_sdk-0.1.0-py3-none-any.whl",
    windows:
      "Get-FileHash -Algorithm SHA256 agentwatch_sdk-0.1.0-py3-none-any.whl",
  });
});
