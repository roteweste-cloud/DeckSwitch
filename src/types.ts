export type HotkeyMode = "single" | "double" | "hold" | "combo";
export type ChromeFullscreenMode = "fullscreen" | "kiosk";
export type ResolutionOption = "1280x800" | "Native" | "Default";
export type RecordTarget = "switch" | "f11";

export interface HotkeyConfig {
  buttons: string[];
  mode: HotkeyMode;
  hold_ms: number;
  double_ms: number;
  enabled: boolean;
}

export interface ChromeConfig {
  mode: ChromeFullscreenMode;
  resolution: ResolutionOption;
  scale_factor: number;
  start_url: string;
}

export interface DeckSwitchSettings {
  version: number;
  switch_hotkey: HotkeyConfig;
  f11_hotkey: HotkeyConfig;
  f11_only_in_companion: boolean;
  auto_screenshot_on_switch_to_companion: boolean;
  companion_app_id: number | null;
  companion_name: string;
  chrome: ChromeConfig;
}

export interface RecordedHotkeyEvent {
  target: RecordTarget;
  ok: boolean;
  buttons?: string[];
  mode?: HotkeyMode;
  reason?: "timeout" | "protected";
  button?: string;
}

export interface InputStatus {
  hid: {
    connected: boolean;
    device: string | null;
    error: string | null;
  };
  evdev: {
    count: number;
    devices: string[];
  };
  uinput: {
    ready: boolean;
    error: string | null;
  };
  screenshot?: ScreenshotStatus;
}

export interface ScreenshotStatus {
  ready: boolean;
  last_ok: boolean | null;
  last_method: string | null;
  last_size: string | null;
  last_bytes: number;
  last_displays: string[];
  last_error: string | null;
  timestamp: number;
}

export interface ScreenshotCaptureResult {
  ok: boolean;
  method: string | null;
  width: number;
  height: number;
  bytes: number;
  displays: string[];
  error: string | null;
}

export interface ChromeFlatpakInfo {
  installed: boolean;
  flatpak_id: string;
  desktop_path: string | null;
  exe_path: string;
  start_dir: string;
  base_launch_options: string;
}

export interface AppSummary {
  appid: number;
  gameid: string;
  name: string;
  isShortcut: boolean;
}

export interface SteamAppOverviewLike {
  appid: number;
  display_name?: string;
  gameid?: string;
  BIsShortcut?: () => boolean;
  GetGameID?: () => string;
}

export const DEFAULT_SETTINGS: DeckSwitchSettings = {
  version: 1,
  switch_hotkey: {
    buttons: ["DECK:R5"],
    mode: "single",
    hold_ms: 400,
    double_ms: 350,
    enabled: true,
  },
  f11_hotkey: {
    buttons: ["DECK:L5"],
    mode: "single",
    hold_ms: 400,
    double_ms: 350,
    enabled: false,
  },
  f11_only_in_companion: true,
  auto_screenshot_on_switch_to_companion: true,
  companion_app_id: null,
  companion_name: "Google Chrome",
  chrome: {
    mode: "fullscreen",
    resolution: "1280x800",
    scale_factor: 1.0,
    start_url: "",
  },
};
