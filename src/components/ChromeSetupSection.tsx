import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  TextField,
} from "@decky/ui";
import React, { type FC, useEffect, useMemo, useState } from "react";
import type {
  AppSummary,
  ChromeConfig,
  ChromeFullscreenMode,
  DeckSwitchSettings,
  ResolutionOption,
} from "../types";

interface ChromeSetupSectionProps {
  settings: DeckSwitchSettings;
  allApps: AppSummary[];
  resolvedCompanion: AppSummary | null;
  setupMessage: string | null;
  isApplying: boolean;
  onSelectCompanion: (appId: number | null, name: string) => void;
  onUpdateChrome: (patch: Partial<ChromeConfig>) => void;
  onApplyChromeSetup: () => void;
}

const CHROME_MODE_OPTIONS: Array<{ data: ChromeFullscreenMode; label: string }> = [
  { data: "fullscreen", label: "F11-Vollbild (Leiste per Taste)" },
  { data: "kiosk", label: "Kiosk-Modus (immer ohne Leiste)" },
];

const RESOLUTION_OPTIONS: Array<{ data: ResolutionOption; label: string }> = [
  { data: "1280x800", label: "1280×800 (Steam Deck)" },
  { data: "Native", label: "Nativ" },
  { data: "Default", label: "Standard" },
];

export const ChromeSetupSection: FC<ChromeSetupSectionProps> = ({
  settings,
  allApps,
  resolvedCompanion,
  setupMessage,
  isApplying,
  onSelectCompanion,
  onUpdateChrome,
  onApplyChromeSetup,
}) => {
  const [urlDraft, setUrlDraft] = useState(settings.chrome.start_url);
  const [showAdvanced, setShowAdvanced] = useState(false);

  useEffect(() => {
    setUrlDraft(settings.chrome.start_url);
  }, [settings.chrome.start_url]);

  const companionOptions = useMemo(() => {
    const shortcuts = allApps.filter((a) => a.isShortcut);
    const others = allApps.filter((a) => !a.isShortcut);
    const opts: Array<{ data: number; label: string }> = [
      {
        data: 0,
        label: resolvedCompanion
          ? `Automatisch (${resolvedCompanion.name})`
          : "Automatisch (Google Chrome)",
      },
    ];
    for (const app of shortcuts) {
      opts.push({ data: app.appid, label: `${app.name} (Non-Steam)` });
    }
    for (const app of others) {
      opts.push({ data: app.appid, label: app.name });
    }
    return opts;
  }, [allApps, resolvedCompanion]);

  return (
    <PanelSection title="Begleit-App & Chrome-Vollbild">
      <PanelSectionRow>
        <DropdownItem
          label="Begleit-App"
          rgOptions={companionOptions}
          selectedOption={settings.companion_app_id ?? 0}
          onChange={(opt) => {
            const id = opt.data as number;
            if (id === 0) {
              onSelectCompanion(null, "Google Chrome");
            } else {
              const found = allApps.find((a) => a.appid === id);
              onSelectCompanion(id, found?.name ?? `App ${id}`);
            }
          }}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem layout="below" disabled={isApplying} onClick={onApplyChromeSetup}>
          {isApplying
            ? "Richte Chrome ein …"
            : "Chrome für 100 % Vollbild einrichten"}
        </ButtonItem>
      </PanelSectionRow>

      {setupMessage && (
        <PanelSectionRow>
          <div style={{ fontSize: "12px", opacity: 0.9, padding: "2px 0" }}>
            {setupMessage}
          </div>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <DropdownItem
          label="Vollbild-Art"
          rgOptions={CHROME_MODE_OPTIONS}
          selectedOption={settings.chrome.mode}
          onChange={(opt) => onUpdateChrome({ mode: opt.data as ChromeFullscreenMode })}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => setShowAdvanced((v) => !v)}>
          {showAdvanced ? "Chrome-Optionen ausblenden" : "Chrome-Optionen anzeigen"}
        </ButtonItem>
      </PanelSectionRow>

      {showAdvanced && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="Auflösung"
              rgOptions={RESOLUTION_OPTIONS}
              selectedOption={settings.chrome.resolution}
              onChange={(opt) => onUpdateChrome({ resolution: opt.data as ResolutionOption })}
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <SliderField
              label="Skalierung"
              value={settings.chrome.scale_factor}
              min={0.75}
              max={2.0}
              step={0.05}
              showValue
              valueSuffix="×"
              onChange={(val) =>
                onUpdateChrome({ scale_factor: Math.round(val * 20) / 20 })
              }
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <TextField
              label="Start-URL (optional)"
              description="z. B. https://www.google.com"
              value={urlDraft}
              onChange={(e) => setUrlDraft(e.target.value)}
              onBlur={() => onUpdateChrome({ start_url: urlDraft.trim() })}
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => onUpdateChrome({ start_url: urlDraft.trim() })}
            >
              Start-URL übernehmen
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
};
