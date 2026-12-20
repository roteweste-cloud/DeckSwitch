import {
  addEventListener,
  definePlugin,
  removeEventListener,
} from "@decky/api";
import {
  ButtonItem,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import React, { type FC, useCallback, useEffect, useState } from "react";
import { FaExchangeAlt } from "react-icons/fa";
import { ChromeSetupSection } from "./components/ChromeSetupSection";
import { HotkeySection } from "./components/HotkeySection";
import { backend } from "./services/backend";
import { applyChromeFullscreenConfig } from "./services/chromeSetup";
import {
  AppFocusTracker,
  getAllApps,
  getRunningApps,
  resolveCompanionApp,
} from "./services/switcher";
import {
  type AppSummary,
  type ChromeConfig,
  DEFAULT_SETTINGS,
  type DeckSwitchSettings,
  type HotkeyConfig,
  type InputStatus,
  type RecordTarget,
  type RecordedHotkeyEvent,
} from "./types";
import { formatButtonLabel } from "./utils/buttonLabels";

// Shared live plugin state so background hotkey events work even while QAM is closed
let currentSettings: DeckSwitchSettings = DEFAULT_SETTINGS;
const focusTracker = new AppFocusTracker(() => currentSettings);

const Content: FC = () => {
  const [settings, setSettings] = useState<DeckSwitchSettings>(currentSettings);
  const [runningApps, setRunningApps] = useState<AppSummary[]>(() => getRunningApps());
  const [allApps, setAllApps] = useState<AppSummary[]>(() => getAllApps());
  const [activeAppId, setActiveAppId] = useState<number | null>(() => focusTracker.getActiveAppId());
  const [inputStatus, setInputStatus] = useState<InputStatus | null>(null);
  const [recordingTarget, setRecordingTarget] = useState<RecordTarget | null>(null);
  const [recordMessage, setRecordMessage] = useState<string | null>(null);
  const [setupMessage, setSetupMessage] = useState<string | null>(null);
  const [isApplyingChrome, setIsApplyingChrome] = useState(false);

  const refreshStatus = useCallback(async () => {
    try {
      const status = await backend.getInputStatus();
      setInputStatus(status);
    } catch {
      // Ignore if backend is still initializing
    }
  }, []);

  const persistSettings = useCallback(async (patch: Partial<DeckSwitchSettings>) => {
    const optimistic: DeckSwitchSettings = {
      ...currentSettings,
      ...patch,
      switch_hotkey: patch.switch_hotkey
        ? { ...currentSettings.switch_hotkey, ...patch.switch_hotkey }
        : currentSettings.switch_hotkey,
      f11_hotkey: patch.f11_hotkey
        ? { ...currentSettings.f11_hotkey, ...patch.f11_hotkey }
        : currentSettings.f11_hotkey,
      chrome: patch.chrome
        ? { ...currentSettings.chrome, ...patch.chrome }
        : currentSettings.chrome,
    };
    currentSettings = optimistic;
    setSettings(optimistic);
    focusTracker.pushCompanionState();

    try {
      const saved = await backend.saveSettings(patch);
      if (saved && saved.switch_hotkey) {
        currentSettings = saved;
        setSettings(saved);
        focusTracker.pushCompanionState();
      }
    } catch (err) {
      console.error("[DeckSwitch] Einstellungen konnten nicht gespeichert werden:", err);
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    backend
      .getSettings()
      .then((loaded) => {
        if (!mounted || !loaded?.switch_hotkey) {
          return;
        }
        currentSettings = loaded;
        setSettings(loaded);
        focusTracker.pushCompanionState();
      })
      .catch(() => undefined);

    void refreshStatus();
    setAllApps(getAllApps());
    setRunningApps(getRunningApps());
    setActiveAppId(focusTracker.getActiveAppId());

    const unsubscribe = focusTracker.subscribe(() => {
      if (!mounted) {
        return;
      }
      setRunningApps(getRunningApps());
      setActiveAppId(focusTracker.getActiveAppId());
    });

    const recordedListener = addEventListener<[payload: RecordedHotkeyEvent]>(
      "deckswitch:recorded",
      (payload) => {
        if (!mounted) {
          return;
        }
        setRecordingTarget(null);
        if (!payload.ok) {
          if (payload.reason === "protected") {
            const label = payload.button ? formatButtonLabel(payload.button) : "Diese Taste";
            setRecordMessage(
              `${label} ist für Steam reserviert und nur als 2-Tasten-Kombi nutzbar.`
            );
          } else {
            setRecordMessage("Aufnahme abgelaufen (keine Taste erkannt).");
          }
          return;
        }
        const buttons = payload.buttons ?? [];
        const mode = payload.mode ?? (buttons.length >= 2 ? "combo" : "single");
        setRecordMessage(
          `Gespeichert: ${buttons.map(formatButtonLabel).join(" + ")}`
        );
        if (payload.target === "switch") {
          void persistSettings({
            switch_hotkey: { ...currentSettings.switch_hotkey, buttons, mode, enabled: true },
          });
        } else {
          void persistSettings({
            f11_hotkey: { ...currentSettings.f11_hotkey, buttons, mode, enabled: true },
          });
        }
      }
    );

    return () => {
      mounted = false;
      unsubscribe();
      removeEventListener("deckswitch:recorded", recordedListener);
      void backend.stopRecording().catch(() => undefined);
    };
  }, [persistSettings, refreshStatus]);

  const handleStartRecord = async (target: RecordTarget) => {
    setRecordMessage("Bitte jetzt eine Taste oder 2-Tasten-Kombi drücken …");
    setRecordingTarget(target);
    try {
      await backend.startRecording(target);
    } catch {
      setRecordingTarget(null);
      setRecordMessage("Aufnahme konnte nicht gestartet werden.");
    }
  };

  const handleStopRecord = async () => {
    setRecordingTarget(null);
    setRecordMessage(null);
    await backend.stopRecording().catch(() => undefined);
  };

  const handleUpdateSwitch = (patch: Partial<HotkeyConfig>) => {
    void persistSettings({
      switch_hotkey: { ...currentSettings.switch_hotkey, ...patch },
    });
  };

  const handleUpdateF11 = (patch: Partial<HotkeyConfig>) => {
    void persistSettings({
      f11_hotkey: { ...currentSettings.f11_hotkey, ...patch },
    });
  };

  const handleUpdateChrome = (patch: Partial<ChromeConfig>) => {
    void persistSettings({
      chrome: { ...currentSettings.chrome, ...patch },
    });
  };

  const handleApplyChromeSetup = async () => {
    setIsApplyingChrome(true);
    setSetupMessage(null);
    try {
      const explicitApp =
        settings.companion_app_id !== null
          ? allApps.find((a) => a.appid === settings.companion_app_id) ?? null
          : null;
      const result = await applyChromeFullscreenConfig(settings.chrome, explicitApp);
      setSetupMessage(result.message);
      if (result.ok) {
        const refreshed = await backend.getSettings().catch(() => null);
        if (refreshed?.switch_hotkey) {
          currentSettings = refreshed;
          setSettings(refreshed);
        }
        setAllApps(getAllApps());
      }
    } catch (err) {
      setSetupMessage(`Fehler: ${String(err)}`);
    } finally {
      setIsApplyingChrome(false);
    }
  };

  const resolvedCompanion = resolveCompanionApp(settings);

  return (
    <>
      <PanelSection title="Schnellwechsel">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() => {
              void focusTracker.performSmartSwitch();
            }}
          >
            Jetzt wechseln
          </ButtonItem>
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Auto-Screenshot → Zwischenablage"
            description="Beim Wechsel vom Spiel zu Chrome automatisch einen Spiel-Screenshot in die Zwischenablage kopieren."
            checked={settings.auto_screenshot_on_switch_to_companion}
            onChange={(val) =>
              void persistSettings({ auto_screenshot_on_switch_to_companion: val })
            }
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() => {
              void backend.sendF11();
            }}
          >
            Chrome-Vollbild (F11) umschalten
          </ButtonItem>
        </PanelSectionRow>

        {runningApps.length > 0 && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "12px", opacity: 0.75, paddingTop: "6px" }}>
                Laufende Apps ({runningApps.length}):
              </div>
            </PanelSectionRow>
            {runningApps.map((app) => {
              const isActive = app.appid === activeAppId;
              return (
                <PanelSectionRow key={app.appid}>
                  <ButtonItem
                    layout="below"
                    onClick={() => {
                      void focusTracker.switchToApp(app);
                    }}
                  >
                    {isActive ? `● ${app.name} (Aktiv)` : app.name}
                  </ButtonItem>
                </PanelSectionRow>
              );
            })}
          </>
        )}
      </PanelSection>

      <HotkeySection
        settings={settings}
        recordingTarget={recordingTarget}
        recordMessage={recordMessage}
        onUpdateSwitch={handleUpdateSwitch}
        onUpdateF11={handleUpdateF11}
        onToggleF11OnlyCompanion={(val) => void persistSettings({ f11_only_in_companion: val })}
        onStartRecord={(target) => void handleStartRecord(target)}
        onStopRecord={() => void handleStopRecord()}
      />

      <ChromeSetupSection
        settings={settings}
        allApps={allApps}
        resolvedCompanion={resolvedCompanion}
        setupMessage={setupMessage}
        isApplying={isApplyingChrome}
        onSelectCompanion={(appId, name) =>
          void persistSettings({ companion_app_id: appId, companion_name: name })
        }
        onUpdateChrome={handleUpdateChrome}
        onApplyChromeSetup={() => void handleApplyChromeSetup()}
      />

      <PanelSection title="Systemstatus">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", lineHeight: 1.5, opacity: 0.85 }}>
            <div>
              Steam Deck Controller:{" "}
              <strong>
                {inputStatus?.hid.connected
                  ? "Verbunden"
                  : inputStatus?.hid.error ?? "Nicht verbunden"}
              </strong>
            </div>
            <div>
              Externe Geräte:{" "}
              <strong>{inputStatus ? inputStatus.evdev.count : "–"}</strong>
            </div>
            <div>
              F11-Tastatur:{" "}
              <strong>
                {inputStatus?.uinput.ready
                  ? "Bereit"
                  : inputStatus?.uinput.error ?? "Nicht bereit"}
              </strong>
            </div>
            <div>
              Auto-Screenshot:{" "}
              <strong>
                {inputStatus?.screenshot?.last_ok === true
                  ? `OK (${inputStatus.screenshot.last_size ?? "?"}, ${Math.round(
                      (inputStatus.screenshot.last_bytes ?? 0) / 1024
                    )} KB)`
                  : inputStatus?.screenshot?.last_ok === false
                  ? inputStatus.screenshot.last_error ?? "Fehlgeschlagen"
                  : inputStatus?.screenshot?.ready
                  ? "Bereit"
                  : "Nicht aktiv"}
              </strong>
            </div>
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => void refreshStatus()}>
            Status aktualisieren
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
};

export default definePlugin(() => {
  // Load saved settings immediately on frontend init (silent, no toasts)
  backend
    .getSettings()
    .then((loaded) => {
      if (loaded?.switch_hotkey) {
        currentSettings = loaded;
      }
      focusTracker.pushCompanionState();
    })
    .catch(() => undefined);

  try {
    focusTracker.start();
  } catch (err) {
    console.warn("[DeckSwitch] focusTracker.start() fehlgeschlagen:", err);
  }

  let triggerListener: ((action: string) => void) | undefined;
  try {
    triggerListener = addEventListener<[action: string]>(
      "deckswitch:trigger",
      (action) => {
        if (action === "switch") {
          void focusTracker.performSmartSwitch();
        }
      }
    );
  } catch (err) {
    console.warn("[DeckSwitch] Event-Listener konnte nicht registriert werden:", err);
  }

  return {
    name: "DeckSwitch",
    titleView: (
      <div className={staticClasses?.Title ?? ""}>DeckSwitch</div>
    ),
    content: <Content />,
    icon: <FaExchangeAlt />,
    onDismount() {
      if (triggerListener) {
        try {
          removeEventListener("deckswitch:trigger", triggerListener);
        } catch {
          // Ignore cleanup errors
        }
      }
      try {
        focusTracker.stop();
      } catch {
        // Ignore cleanup errors
      }
    },
  };
});
