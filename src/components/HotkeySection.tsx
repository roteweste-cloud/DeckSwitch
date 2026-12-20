import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
} from "@decky/ui";
import React, { type FC } from "react";
import type { DeckSwitchSettings, HotkeyConfig, HotkeyMode, RecordTarget } from "../types";
import { formatHotkeySummary, MODE_OPTIONS } from "../utils/buttonLabels";

interface HotkeySectionProps {
  settings: DeckSwitchSettings;
  recordingTarget: RecordTarget | null;
  recordMessage: string | null;
  onUpdateSwitch: (patch: Partial<HotkeyConfig>) => void;
  onUpdateF11: (patch: Partial<HotkeyConfig>) => void;
  onToggleF11OnlyCompanion: (value: boolean) => void;
  onStartRecord: (target: RecordTarget) => void;
  onStopRecord: () => void;
}

const QUICK_PRESETS: Array<{ label: string; buttons: string[]; mode: HotkeyMode }> = [
  { label: "R5", buttons: ["DECK:R5"], mode: "single" },
  { label: "L5", buttons: ["DECK:L5"], mode: "single" },
  { label: "L4 + R4", buttons: ["DECK:L4", "DECK:R4"], mode: "combo" },
  { label: "L5 + R5", buttons: ["DECK:L5", "DECK:R5"], mode: "combo" },
];

export const HotkeySection: FC<HotkeySectionProps> = ({
  settings,
  recordingTarget,
  recordMessage,
  onUpdateSwitch,
  onUpdateF11,
  onToggleF11OnlyCompanion,
  onStartRecord,
  onStopRecord,
}) => {
  const sw = settings.switch_hotkey;
  const f11 = settings.f11_hotkey;

  return (
    <PanelSection title="Tastenbelegung">
      <PanelSectionRow>
        <div style={{ fontSize: "12px", opacity: 0.8, padding: "4px 0" }}>
          Wechsel-Taste: <strong>{formatHotkeySummary(sw)}</strong>
        </div>
      </PanelSectionRow>

      <PanelSectionRow>
        <ButtonItem
          layout="below"
          onClick={() => (recordingTarget === "switch" ? onStopRecord() : onStartRecord("switch"))}
        >
          {recordingTarget === "switch"
            ? "Aufnahme läuft … (Abbrechen)"
            : "Wechsel-Taste aufnehmen"}
        </ButtonItem>
      </PanelSectionRow>

      {recordMessage && (
        <PanelSectionRow>
          <div style={{ fontSize: "12px", color: "#f5c451", padding: "2px 0" }}>
            {recordMessage}
          </div>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <DropdownItem
          label="Auslöse-Art (Wechsel)"
          rgOptions={MODE_OPTIONS}
          selectedOption={sw.mode}
          onChange={(opt) => {
            const nextMode = opt.data as HotkeyMode;
            if (nextMode === "combo" && sw.buttons.length < 2) {
              onStartRecord("switch");
              return;
            }
            onUpdateSwitch({ mode: nextMode });
          }}
        />
      </PanelSectionRow>

      {sw.mode === "hold" && (
        <PanelSectionRow>
          <SliderField
            label="Haltedauer"
            value={sw.hold_ms}
            min={150}
            max={1500}
            step={50}
            showValue
            valueSuffix=" ms"
            onChange={(val) => onUpdateSwitch({ hold_ms: Math.round(val) })}
          />
        </PanelSectionRow>
      )}

      {sw.mode === "double" && (
        <PanelSectionRow>
          <SliderField
            label="Doppeltipp-Fenster"
            value={sw.double_ms}
            min={150}
            max={700}
            step={25}
            showValue
            valueSuffix=" ms"
            onChange={(val) => onUpdateSwitch({ double_ms: Math.round(val) })}
          />
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <DropdownItem
          label="Schnell-Preset"
          rgOptions={QUICK_PRESETS.map((p, idx) => ({ data: idx, label: p.label }))}
          selectedOption={QUICK_PRESETS.findIndex(
            (p) =>
              p.mode === sw.mode &&
              p.buttons.length === sw.buttons.length &&
              p.buttons.every((b, i) => sw.buttons[i] === b)
          )}
          strDefaultLabel="Eigene Belegung"
          onChange={(opt) => {
            const preset = QUICK_PRESETS[opt.data as number];
            if (preset) {
              onUpdateSwitch({ buttons: preset.buttons, mode: preset.mode, enabled: true });
            }
          }}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ToggleField
          label="Wechsel-Hotkey aktiv"
          checked={sw.enabled}
          onChange={(checked) => onUpdateSwitch({ enabled: checked })}
        />
      </PanelSectionRow>

      <PanelSectionRow>
        <ToggleField
          label="F11-Vollbild-Taste aktiv"
          description={`Aktuell: ${formatHotkeySummary(f11)}`}
          checked={f11.enabled}
          onChange={(checked) => onUpdateF11({ enabled: checked })}
        />
      </PanelSectionRow>

      {f11.enabled && (
        <>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => (recordingTarget === "f11" ? onStopRecord() : onStartRecord("f11"))}
            >
              {recordingTarget === "f11"
                ? "F11-Aufnahme läuft … (Abbrechen)"
                : "F11-Taste aufnehmen"}
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <DropdownItem
              label="Auslöse-Art (F11)"
              rgOptions={MODE_OPTIONS}
              selectedOption={f11.mode}
              onChange={(opt) => {
                const nextMode = opt.data as HotkeyMode;
                if (nextMode === "combo" && f11.buttons.length < 2) {
                  onStartRecord("f11");
                  return;
                }
                onUpdateF11({ mode: nextMode });
              }}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              label="F11 nur in Begleit-App aktiv"
              description="Schützt Spiele vor versehentlichem F11"
              checked={settings.f11_only_in_companion}
              onChange={onToggleF11OnlyCompanion}
            />
          </PanelSectionRow>
        </>
      )}
    </PanelSection>
  );
};
