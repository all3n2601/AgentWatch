/** What the Deactivate dialog offers for a user's own SDK keys, from `activeKeysCreated`. */
export type RevokeKeysChoice =
  { offered: false; text: string } | { offered: true; label: string };

/**
 * The deactivate dialog's key option, counted when the page loaded. With no active keys there
 * is nothing to revoke, so the dialog says so instead of offering it; an unknown count (the key
 * list could not be read) still offers it and says the number is unknown, never zero.
 */
export function revokeKeysChoice(
  activeKeysCreated: number | null,
): RevokeKeysChoice {
  if (activeKeysCreated === null)
    return {
      offered: true,
      label:
        "Also revoke the SDK keys they created (how many could not be read)",
    };
  if (activeKeysCreated === 0)
    return {
      offered: false,
      text: "They have created no active SDK keys, so no key is revoked.",
    };
  return {
    offered: true,
    label:
      activeKeysCreated === 1
        ? "Also revoke the 1 SDK key they created"
        : `Also revoke the ${activeKeysCreated.toLocaleString("en-US")} SDK keys they created`,
  };
}
