import type { HotkeyConfig, HotkeyMode } from "../types";

const FRIENDLY_LABELS: Record<string, string> = {
  "DECK:A": "A",
  "DECK:B": "B",
  "DECK:X": "X",
  "DECK:Y": "Y",
  "DECK:L1": "L1",
  "DECK:R1": "R1",
  "DECK:L2": "L2",
  "DECK:R2": "R2",
  "DECK:L3": "L3",
  "DECK:R3": "R3",
  "DECK:L4": "L4",
  "DECK:R4": "R4",
  "DECK:L5": "L5",
  "DECK:R5": "R5",
  "DECK:DPAD_UP": "Steuerkreuz ↑",
  "DECK:DPAD_DOWN": "Steuerkreuz ↓",
  "DECK:DPAD_LEFT": "Steuerkreuz ←",
  "DECK:DPAD_RIGHT": "Steuerkreuz →",
  "DECK:VIEW": "View (⧉)",
  "DECK:MENU": "Menü (≡)",
  "DECK:STEAM": "STEAM",
  "DECK:QAM": "QAM (•••)",
  "DECK:LPAD_CLICK": "Linkes Trackpad",
  "DECK:RPAD_CLICK": "Rechtes Trackpad",
  "EXT:BTN_SOUTH": "Ext A/✕",
  "EXT:BTN_EAST": "Ext B/○",
  "EXT:BTN_NORTH": "Ext Y/△",
  "EXT:BTN_WEST": "Ext X/□",
  "EXT:BTN_TL": "Ext L1/LB",
  "EXT:BTN_TR": "Ext R1/RB",
  "EXT:BTN_TL2": "Ext L2/LT",
  "EXT:BTN_TR2": "Ext R2/RT",
  "EXT:BTN_SELECT": "Ext Select",
  "EXT:BTN_START": "Ext Start",
  "EXT:BTN_MODE": "Ext Guide",
  "EXT:BTN_THUMBL": "Ext L3",
  "EXT:BTN_THUMBR": "Ext R3",
};

export function formatButtonLabel(buttonId: string): string {
  if (FRIENDLY_LABELS[buttonId]) {
    return FRIENDLY_LABELS[buttonId];
  }
  if (buttonId.startsWith("KEY:")) {
    return `Taste ${buttonId.slice(4)}`;
  }
  if (buttonId.startsWith("EXT:")) {
    return `Ext ${buttonId.slice(4)}`;
  }
  if (buttonId.startsWith("DECK:")) {
    return buttonId.slice(5);
  }
  return buttonId;
}

export function formatHotkeySummary(config: HotkeyConfig): string {
  if (!config.enabled) {
    return "Deaktiviert";
  }
  if (!config.buttons.length) {
    return "Nicht belegt";
  }
  const buttonsText = config.buttons.map(formatButtonLabel).join(" + ");
  const modeMap: Record<HotkeyMode, string> = {
    single: "Einzelklick",
    double: "Doppeltippen",
    hold: `Halten (${config.hold_ms} ms)`,
    combo: "Kombi",
  };
  return `${buttonsText} · ${modeMap[config.mode]}`;
}

export const MODE_OPTIONS: Array<{ data: HotkeyMode; label: string }> = [
  { data: "single", label: "Einzelklick" },
  { data: "double", label: "Doppeltippen" },
  { data: "hold", label: "Gedrückthalten" },
  { data: "combo", label: "2-Tasten-Kombi" },
];
