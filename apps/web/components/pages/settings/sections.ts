/**
 * The settings tabs, in order. `id` is the `?view=` value; `headingId` labels
 * the section inside the tab's panel.
 */
export const SETTINGS_TABS = [
  { id: "workspace", label: "Workspace", headingId: "settings-workspace" },
  { id: "display", label: "Display", headingId: "settings-display" },
  { id: "data", label: "Data connection", headingId: "settings-data" },
  { id: "insights", label: "Insights", headingId: "settings-insights" },
] as const;

export type SettingsTabId = (typeof SETTINGS_TABS)[number]["id"];

/**
 * The tabs a member sees ahead of the display ones; their content is rendered on the server.
 * `wide` tabs fill the content width instead of the preference tabs' reading width.
 */
export const ACCOUNT_TABS = [
  {
    id: "account",
    label: "Account",
    headingId: "settings-account",
    wide: true,
  },
  { id: "keys", label: "SDK keys", headingId: "settings-keys" },
  { id: "sdk", label: "SDK", headingId: "settings-sdk" },
] as const;
