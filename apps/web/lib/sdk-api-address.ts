// The API address the SDK tab puts in a member's first-run commands. Members are not shown the
// worker's own address (`AGENTWATCH_API_URL`: it is where the web server reaches the worker, which
// need not be where an SDK user can), so an operator sets `AGENTWATCH_SDK_API_URL` to the address
// SDK users can reach. The value is read on the server only and is not a secret, but it is
// validated here because it is substituted into a shell command the member is told to run.

export const SDK_API_URL_VARIABLE = "AGENTWATCH_SDK_API_URL";
/** Longer than any real origin plus path; bounds what a misconfiguration can put on the page. */
export const MAX_SDK_API_URL_CHARACTERS = 200;

// Scheme, host (letters, digits, dot, hyphen, an IPv6 literal) with an optional port, and an
// optional path of unreserved characters. No userinfo, query, fragment, quote, space or shell
// metacharacter can match, so an accepted value is safe to show unquoted in a command.
const SDK_API_URL_PATTERN =
  /^(https?):\/\/([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?((?:\/[A-Za-z0-9._~-]+)*)\/?$/;

/**
 * The normalised address (no trailing slash), or `null` when `raw` is unset, empty or invalid.
 * `invalid` is true only when a value was given and refused.
 */
export function parseSdkApiAddress(raw: string | undefined): {
  address: string | null;
  invalid: boolean;
} {
  const value = raw?.trim() ?? "";
  if (value === "") return { address: null, invalid: false };
  const refused = { address: null, invalid: true };
  if (value.length > MAX_SDK_API_URL_CHARACTERS) return refused;
  const match = SDK_API_URL_PATTERN.exec(value);
  if (!match) return refused;
  const port = match[3] === undefined ? null : Number(match[3].slice(1));
  if (port !== null && port > 65535) return refused;
  try {
    new URL(value);
  } catch {
    return refused;
  }
  const [, scheme, host, portText = "", path = ""] = match;
  return { address: `${scheme}://${host}${portText}${path}`, invalid: false };
}

/**
 * A reader of `AGENTWATCH_SDK_API_URL` that logs once, without the value, when it is refused,
 * so a typo is visible to the operator and never rendered to a member.
 */
export function createSdkApiAddressReader(
  log: (message: string) => void = (message) => console.error(message),
): (raw: string | undefined) => string | null {
  let warned = false;
  return (raw) => {
    const { address, invalid } = parseSdkApiAddress(raw);
    if (invalid && !warned) {
      warned = true;
      log(
        `${SDK_API_URL_VARIABLE} is not a plain http or https address (no username, password, query or fragment; at most ${MAX_SDK_API_URL_CHARACTERS} characters), so it is ignored and the SDK tab shows a placeholder. Use an address such as https://agentwatch.example.com.`,
      );
    }
    return address;
  };
}

const readSdkApiAddress = createSdkApiAddressReader();

/** The operator-configured address for this process, or `null`. */
export function configuredSdkApiAddress(
  env: Record<string, string | undefined> = process.env,
): string | null {
  return readSdkApiAddress(env[SDK_API_URL_VARIABLE]);
}
