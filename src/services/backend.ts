import { call } from "@decky/api";
import type {
  ChromeFlatpakInfo,
  DeckSwitchSettings,
  InputStatus,
  ScreenshotCaptureResult,
} from "../types";

export const backend = {
  getSettings: () => call<[], DeckSwitchSettings>("get_settings"),
  saveSettings: (settings: Partial<DeckSwitchSettings>) =>
    call<[new_settings: Partial<DeckSwitchSettings>], DeckSwitchSettings>("save_settings", settings),
  startRecording: (target: "switch" | "f11") =>
    call<[target: "switch" | "f11"], boolean>("start_recording", target),
  stopRecording: () => call<[], boolean>("stop_recording"),
  sendF11: () => call<[], boolean>("send_f11"),
  captureScreenshotToClipboard: () =>
    call<[], ScreenshotCaptureResult>("capture_screenshot_to_clipboard"),
  setActiveAppState: (isCompanionFocused: boolean) =>
    call<[is_companion_focused: boolean], void>("set_active_app_state", isCompanionFocused),
  getInputStatus: () => call<[], InputStatus>("get_input_status"),
  checkChromeFlatpak: () => call<[], ChromeFlatpakInfo>("check_chrome_flatpak"),
};
