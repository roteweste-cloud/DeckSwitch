import type { AppSummary, ChromeConfig } from "../types";
import { buildChromeLaunchOptions } from "../utils/chromeFlags";
import { backend } from "./backend";
import { findAutoChromeApp } from "./switcher";

interface AppDetailsSnapshot {
  strShortcutLaunchOptions?: string;
  bOverrideInternalResolution?: boolean;
}

export interface ChromeSetupResult {
  ok: boolean;
  appId?: number;
  createdShortcut?: boolean;
  launchOptions?: string;
  message: string;
}

function readAppDetails(appId: number, timeoutMs = 1500): Promise<AppDetailsSnapshot | null> {
  const register = window.SteamClient?.Apps?.RegisterForAppDetails;
  if (!register) {
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    let settled = false;
    let handle: { unregister: () => void } | null = null;
    const timer = window.setTimeout(() => {
      if (!settled) {
        settled = true;
        handle?.unregister();
        resolve(null);
      }
    }, timeoutMs);

    try {
      handle = register(appId, (details) => {
        if (!settled) {
          settled = true;
          window.clearTimeout(timer);
          handle?.unregister();
          resolve(details ?? null);
        }
      });
    } catch {
      window.clearTimeout(timer);
      resolve(null);
    }
  });
}

export async function applyChromeFullscreenConfig(
  chromeConfig: ChromeConfig,
  explicitApp?: AppSummary | null
): Promise<ChromeSetupResult> {
  const appsApi = window.SteamClient?.Apps;
  if (!appsApi) {
    return { ok: false, message: "SteamClient.Apps ist nicht verfügbar." };
  }

  const flatpakInfo = await backend.checkChromeFlatpak();
  let targetApp: AppSummary | null = explicitApp ?? findAutoChromeApp();
  let createdShortcut = false;

  if (!targetApp) {
    if (!flatpakInfo.installed) {
      return {
        ok: false,
        message: "Google Chrome (Flatpak) wurde nicht gefunden. Bitte installiere Chrome im Desktop-Modus über Discover.",
      };
    }
    if (!appsApi.AddShortcut) {
      return {
        ok: false,
        message: "Chrome-Verknüpfung fehlt und konnte nicht automatisch angelegt werden.",
      };
    }

    const initialOptions = buildChromeLaunchOptions("", chromeConfig, flatpakInfo.base_launch_options);
    const newAppId = await appsApi.AddShortcut(
      "Google Chrome",
      flatpakInfo.exe_path,
      flatpakInfo.start_dir,
      initialOptions
    );
    if (!newAppId || newAppId <= 0) {
      return { ok: false, message: "Automatisches Anlegen der Chrome-Verknüpfung ist fehlgeschlagen." };
    }
    appsApi.SetShortcutName?.(newAppId, "Google Chrome");
    appsApi.SetShortcutLaunchOptions?.(newAppId, initialOptions);
    targetApp = {
      appid: newAppId,
      gameid: String(newAppId),
      name: "Google Chrome",
      isShortcut: true,
    };
    createdShortcut = true;
  }

  const details = await readAppDetails(targetApp.appid);
  const existingOptions = details?.strShortcutLaunchOptions ?? "";
  const updatedOptions = buildChromeLaunchOptions(
    existingOptions,
    chromeConfig,
    flatpakInfo.base_launch_options
  );

  appsApi.SetShortcutLaunchOptions?.(targetApp.appid, updatedOptions);

  if (appsApi.SetAppResolutionOverride) {
    appsApi.SetAppResolutionOverride(targetApp.appid, chromeConfig.resolution);
  }
  if (
    chromeConfig.resolution !== "Default" &&
    details &&
    details.bOverrideInternalResolution === false &&
    appsApi.ToggleOverrideResolutionForInternalDisplay
  ) {
    appsApi.ToggleOverrideResolutionForInternalDisplay(targetApp.appid);
  }

  // Persist companion selection automatically so Smart-Toggle always knows Chrome
  await backend.saveSettings({
    companion_app_id: targetApp.appid,
    companion_name: targetApp.name,
    chrome: chromeConfig,
  });

  const modeLabel = chromeConfig.mode === "kiosk" ? "Kiosk-Vollbild" : "F11-Vollbild";
  return {
    ok: true,
    appId: targetApp.appid,
    createdShortcut,
    launchOptions: updatedOptions,
    message: createdShortcut
      ? `Chrome-Verknüpfung erstellt und auf ${modeLabel} (${chromeConfig.resolution}) eingestellt.`
      : `Chrome-Startoptionen auf ${modeLabel} (${chromeConfig.resolution}) aktualisiert.`,
  };
}
