// The manager's API as JSDoc types: the same shapes as the Pydantic models in
// tg_manager/api.py. Change both together. Nothing to import; editors read the comments.

/**
 * @typedef {{ built: boolean, config_error: string | null, config_changed: boolean }} SystemInfo
 * @typedef {{ target: string, state: "connected" | "disconnected", detail: string | null,
 *   retry_in_seconds: number | null, created_at: string }} ConnectionInfo
 * @typedef {{ name: string, state: "stopped" | "running" | "stopping" | "failed",
 *   error: string | null, connections: ConnectionInfo[] }} ServiceInfo
 * @typedef {{ name: string | null, actions: string[] }} ScenarioInfo
 * @typedef {{ key: string, service: string, text: string, url: string | null }} PromptInfo
 * @typedef {{ name: string, url: string }} WebUiInfo
 * @typedef {{ name: string, channel_points: boolean | null }} AccountInfo
 * @typedef {{ feature: string, title: string, ready: boolean }} FeatureSetupInfo
 * @typedef {{ key: string | null, title: string, url: string, pages: number,
 *   stage: string | null }} OverlayInfo
 * @typedef {{ show: string, title: string, overlay: string, since: string }} ShowInfo
 * @typedef {{ stage: string, running: ShowInfo | null, waiting: ShowInfo[] }} StageInfo
 * @typedef {{ type: "state", system: SystemInfo, services: ServiceInfo[],
 *   scenario: ScenarioInfo | null, prompts: PromptInfo[], web_uis: WebUiInfo[],
 *   account: AccountInfo | null, overlays: OverlayInfo[], stages: StageInfo[], internet_login: string | null,
 *   feature_setups: FeatureSetupInfo[], setup_finished: boolean }} StateSnapshot
 */

/**
 * WebSocket messages (/ws), told apart by `type`:
 * @typedef {{ type: "message", kind: "command" | "event", name: string, time: string,
 *   data: Record<string, unknown> }} MessageEntry
 * @typedef {{ type: "log", time: number, level: string, logger: string, text: string,
 *   fields: Record<string, string | number | boolean | null> }} LogEntry
 * @typedef {{ type: "history", entries: (MessageEntry | LogEntry)[] }} History
 * @typedef {History | StateSnapshot | MessageEntry | LogEntry} UiMessage
 */

/**
 * Settings (/api/config):
 * @typedef {(string | number)[]} ConfigPath
 * @typedef {{ key: string, title: string, applies: string }} SectionSummary
 * @typedef {SectionSummary & { file: string, schema: object, value: unknown, error: string | null,
 *   overrides: { path: ConfigPath, source: string }[], secrets: ConfigPath[],
 *   version: string }} SectionDetails
 * @typedef {SectionDetails & { changed: ConfigPath[] }} SaveResult
 * @typedef {{ value: unknown, replace: boolean, changed: ConfigPath[],
 *   warnings: string[] }} ImportResult
 * @typedef {{ key: string, title: string, changed: ConfigPath[], warnings: string[],
 *   version: string }} SectionChanges
 * @typedef {{ sections: SectionChanges[], warnings: string[], applied: boolean }} ImportAllResult
 */

/**
 * The guided setup (/api/setup):
 * @typedef {{ enabled: boolean, host: string, port: number, has_password: boolean }} ObsSetup
 * @typedef {{ enabled: boolean, client_id: string | null,
 *   redirect_urls: string[] }} TwitchSetup
 * @typedef {{ obs: ObsSetup, scenarios: Record<string, string[]>, fallback: string | null,
 *   twitch: TwitchSetup, internet: InternetSetup }} SetupDetails
 * @typedef {{ address: string | null, port: number, dev_login: boolean,
 *   admin_from_internet: boolean }} InternetSetup
 * @typedef {{ address: string, outcome: "reached" | "unknown_address" | "no_https" | "unreachable"
 *   | "no_tunnel" | "game_not_found" | "wrong_port" | "other_game" | "other_site",
 *   status: number | null, admin_open: boolean | null }} InternetCheck
 * @typedef {{ scenes: string[], current: string | null }} ObsScenesInfo
 * @typedef {{ outcome: "added" | "reused" | "exists" }} OverlayResult
 */

/**
 * Every error body:
 * @typedef {{ detail: string, errors: { path: ConfigPath, message: string }[] }} ApiErrorBody
 */

export {};
