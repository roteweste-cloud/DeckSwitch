import { Navigation } from "@decky/ui";
import type { AppSummary, DeckSwitchSettings, SteamAppOverviewLike } from "../types";
import { backend } from "./backend";

interface UnregisterableHandle {
  unregister: () => void;
}

const CHROME_KEYWORDS = ["google chrome", "chrome"];

function toSummary(overview: SteamAppOverviewLike): AppSummary {
  const appid = overview.appid;
  let gameid = String(appid);
  try {
    if (typeof overview.GetGameID === "function") {
      gameid = overview.GetGameID();
    } else if (overview.gameid) {
      gameid = String(overview.gameid);
    }
  } catch {
    gameid = String(appid);
  }
  let isShortcut = false;
  try {
    isShortcut = typeof overview.BIsShortcut === "function" ? Boolean(overview.BIsShortcut()) : false;
  } catch {
    isShortcut = false;
  }
  return {
    appid,
    gameid,
    name: typeof overview.display_name === "string" && overview.display_name ? overview.display_name : `App ${appid}`,
    isShortcut,
  };
}

export function getRunningApps(): AppSummary[] {
  try {
    const rawRunning = window.SteamUIStore?.RunningApps;
    if (!rawRunning || typeof rawRunning[Symbol.iterator] !== "function") {
      return [];
    }
    const seen = new Set<number>();
    const result: AppSummary[] = [];
    for (const app of rawRunning) {
      if (!app || typeof app.appid !== "number" || seen.has(app.appid)) {
        continue;
      }
      seen.add(app.appid);
      result.push(toSummary(app));
    }
    return result;
  } catch {
    return [];
  }
}

export function getAllApps(): AppSummary[] {
  try {
    const rawAll = window.appStore?.allApps;
    if (!rawAll || typeof rawAll[Symbol.iterator] !== "function") {
      return [];
    }
    return Array.from(rawAll as Iterable<SteamAppOverviewLike>)
      .filter((app) => Boolean(app && typeof app.appid === "number"))
      .map(toSummary)
      .sort((a, b) => a.name.localeCompare(b.name, "de"));
  } catch {
    return [];
  }
}

export function findAutoChromeApp(): AppSummary | null {
  const apps = getAllApps();
  // Prefer non-Steam shortcut named "Google Chrome"
  const exact = apps.find((a) => a.isShortcut && a.name.trim().toLowerCase() === "google chrome");
  if (exact) {
    return exact;
  }
  const shortcutMatch = apps.find(
    (a) => a.isShortcut && CHROME_KEYWORDS.some((kw) => a.name.toLowerCase().includes(kw))
  );
  if (shortcutMatch) {
    return shortcutMatch;
  }
  return apps.find((a) => a.name.toLowerCase().includes("google chrome")) ?? null;
}

export function resolveCompanionApp(settings: DeckSwitchSettings): AppSummary | null {
  try {
    if (settings.companion_app_id !== null) {
      const overview = window.appStore?.GetAppOverviewByAppID?.(settings.companion_app_id);
      if (overview) {
        return toSummary(overview);
      }
      const found = getAllApps().find((a) => a.appid === settings.companion_app_id);
      if (found) {
        return found;
      }
    }
    return findAutoChromeApp();
  } catch {
    return null;
  }
}

export function focusRunningApp(app: AppSummary): boolean {
  const store = window.SteamUIStore;
  try {
    if (store?.SetRunningApp && store?.NavigateToRunningApp) {
      store.SetRunningApp(app.appid);
      store.NavigateToRunningApp(true);
      try {
        Navigation.CloseSideMenus?.();
      } catch {
        // Ignore if side menus are already closed
      }
      return true;
    }
  } catch (err) {
    console.warn("[DeckSwitch] SetRunningApp/NavigateToRunningApp fehlgeschlagen:", err);
  }

  try {
    if (window.SteamClient?.Apps?.RunGame) {
      window.SteamClient.Apps.RunGame(app.gameid, "", -1, 100);
      try {
        Navigation.CloseSideMenus?.();
      } catch {
        // Ignore
      }
      return true;
    }
  } catch (err) {
    console.warn("[DeckSwitch] RunGame Fallback fehlgeschlagen:", err);
  }
  return false;
}

export function launchApp(app: AppSummary): boolean {
  try {
    if (window.SteamClient?.Apps?.RunGame) {
      window.SteamClient.Apps.RunGame(app.gameid, "", -1, 100);
      try {
        Navigation.CloseSideMenus?.();
      } catch {
        // Ignore
      }
      return true;
    }
  } catch (err) {
    console.warn("[DeckSwitch] Starten fehlgeschlagen:", err);
  }
  return false;
}

export class AppFocusTracker {
  private mru: number[] = [];
  private activeAppId: number | null = null;
  private unregisterFocus: UnregisterableHandle | null = null;
  private unregisterLifetime: UnregisterableHandle | null = null;
  private lastCompanionFocused: boolean | null = null;
  private isSwitching = false;
  private settingsGetter: () => DeckSwitchSettings;
  private onChangeListeners = new Set<() => void>();

  constructor(settingsGetter: () => DeckSwitchSettings) {
    this.settingsGetter = settingsGetter;
  }

  start(): void {
    this.syncFromStore();

    try {
      this.unregisterFocus =
        window.SteamClient?.System?.UI?.RegisterForFocusChangeEvents?.((event) => {
          const focused = event?.focusedApp?.appid;
          if (typeof focused === "number" && focused > 0) {
            this.recordFocus(focused);
          } else {
            this.syncFromStore();
          }
        }) ?? null;
    } catch (err) {
      console.warn("[DeckSwitch] FocusChange-Listener nicht verfügbar:", err);
    }

    try {
      this.unregisterLifetime =
        window.SteamClient?.GameSessions?.RegisterForAppLifetimeNotifications?.(() => {
          this.syncFromStore();
        }) ?? null;
    } catch (err) {
      console.warn("[DeckSwitch] Lifetime-Listener nicht verfügbar:", err);
    }
  }

  stop(): void {
    this.unregisterFocus?.unregister();
    this.unregisterFocus = null;
    this.unregisterLifetime?.unregister();
    this.unregisterLifetime = null;
    this.onChangeListeners.clear();
  }

  subscribe(listener: () => void): () => void {
    this.onChangeListeners.add(listener);
    return () => {
      this.onChangeListeners.delete(listener);
    };
  }

  getActiveAppId(): number | null {
    return this.activeAppId ?? window.SteamUIStore?.MainRunningAppID ?? null;
  }

  recordFocus(appid: number): void {
    if (appid <= 0) {
      return;
    }
    this.activeAppId = appid;
    this.mru = [appid, ...this.mru.filter((id) => id !== appid)];
    this.pruneMru();
    this.pushCompanionState();
    this.notify();
  }

  syncFromStore(): void {
    const running = getRunningApps();
    const runningIds = new Set(running.map((r) => r.appid));
    const mainId = window.SteamUIStore?.MainRunningAppID;
    if (typeof mainId === "number" && mainId > 0 && runningIds.has(mainId)) {
      this.activeAppId = mainId;
      this.mru = [mainId, ...this.mru.filter((id) => id !== mainId)];
    } else if (this.activeAppId !== null && !runningIds.has(this.activeAppId)) {
      this.activeAppId = running[0]?.appid ?? null;
    }
    this.pruneMru(runningIds);
    this.pushCompanionState();
    this.notify();
  }

  pushCompanionState(): void {
    try {
      const settings = this.settingsGetter();
      const companion = resolveCompanionApp(settings);
      const active = this.getActiveAppId();
      const isCompanion = Boolean(companion && active !== null && active === companion.appid);
      if (this.lastCompanionFocused !== isCompanion) {
        this.lastCompanionFocused = isCompanion;
        void backend.setActiveAppState(isCompanion).catch(() => {
          // Ignore transient IPC error during unload
        });
      }
    } catch {
      // Ignore errors while Steam stores are still initializing
    }
  }

  private shouldCaptureBeforeSwitch(
    activeAppId: number | null,
    target: AppSummary,
    settings: DeckSwitchSettings
  ): boolean {
    if (!settings.auto_screenshot_on_switch_to_companion) {
      return false;
    }
    const companion = resolveCompanionApp(settings);
    if (!companion) {
      return false;
    }
    return target.appid === companion.appid && activeAppId !== null && activeAppId !== companion.appid;
  }

  private async maybeCaptureGameScreenshot(
    activeAppId: number | null,
    target: AppSummary,
    settings: DeckSwitchSettings
  ): Promise<void> {
    if (!this.shouldCaptureBeforeSwitch(activeAppId, target, settings)) {
      return;
    }
    try {
      await backend.captureScreenshotToClipboard();
    } catch (err) {
      console.warn("[DeckSwitch] Auto-Screenshot fehlgeschlagen:", err);
    }
  }

  async switchToApp(target: AppSummary): Promise<boolean> {
    if (this.isSwitching) {
      return false;
    }
    this.isSwitching = true;
    try {
      this.syncFromStore();
      const active = this.getActiveAppId();
      const settings = this.settingsGetter();
      await this.maybeCaptureGameScreenshot(active, target, settings);
      const ok = focusRunningApp(target);
      if (ok) {
        this.recordFocus(target.appid);
      }
      return ok;
    } finally {
      this.isSwitching = false;
    }
  }

  /**
   * Smart-Toggle switching (100% silent, no toast popups):
   * - >= 2 running apps: switch to most recently used other running app (Alt+Tab style).
   * - <= 1 running app: launch configured companion app (default: Google Chrome).
   * When switching from a running game to the companion app (Chrome) and enabled in settings,
   * captures a screenshot of the game into the clipboard right before switching focus.
   */
  async performSmartSwitch(): Promise<boolean> {
    if (this.isSwitching) {
      return false;
    }
    this.isSwitching = true;
    try {
      this.syncFromStore();
      const running = getRunningApps();
      const active = this.getActiveAppId();
      const settings = this.settingsGetter();

      if (running.length >= 2) {
        const runningMap = new Map(running.map((app) => [app.appid, app]));
        let target: AppSummary | undefined;

        // Prefer most recently used running app other than currently active
        for (const id of this.mru) {
          if (id !== active && runningMap.has(id)) {
            target = runningMap.get(id);
            break;
          }
        }

        // Fallback: pick companion app if running and not active, otherwise first other running app
        if (!target) {
          const companion = resolveCompanionApp(settings);
          if (companion && companion.appid !== active && runningMap.has(companion.appid)) {
            target = runningMap.get(companion.appid);
          }
        }
        if (!target) {
          target = running.find((app) => app.appid !== active) ?? running[0];
        }

        if (target) {
          await this.maybeCaptureGameScreenshot(active, target, settings);
          const ok = focusRunningApp(target);
          if (ok) {
            this.recordFocus(target.appid);
          }
          return ok;
        }
      }

      // <= 1 running app: ensure companion app is started (or focused if already running)
      const companion = resolveCompanionApp(settings);
      if (!companion) {
        return false;
      }

      const companionRunning = running.find((app) => app.appid === companion.appid);
      if (companionRunning) {
        await this.maybeCaptureGameScreenshot(active, companionRunning, settings);
        const ok = focusRunningApp(companionRunning);
        if (ok) {
          this.recordFocus(companionRunning.appid);
        }
        return ok;
      }

      await this.maybeCaptureGameScreenshot(active, companion, settings);
      const started = launchApp(companion);
      if (started) {
        this.recordFocus(companion.appid);
      }
      return started;
    } finally {
      this.isSwitching = false;
    }
  }

  private pruneMru(runningIds?: Set<number>): void {
    const valid = runningIds ?? new Set(getRunningApps().map((app) => app.appid));
    this.mru = this.mru.filter((id) => valid.has(id));
  }

  private notify(): void {
    for (const listener of this.onChangeListeners) {
      listener();
    }
  }
}
