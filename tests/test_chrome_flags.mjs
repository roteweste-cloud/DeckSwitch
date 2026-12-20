import assert from "node:assert/strict";
import { buildChromeLaunchOptions, DEFAULT_CHROME_BASE_ARGS } from "../src/utils/chromeFlags.ts";
import { formatButtonLabel, formatHotkeySummary } from "../src/utils/buttonLabels.ts";

// 1. Fresh shortcut -> fullscreen flags
const fresh = buildChromeLaunchOptions("", {
  mode: "fullscreen",
  resolution: "1280x800",
  scale_factor: 1.0,
  start_url: "",
});
assert.ok(fresh.startsWith(DEFAULT_CHROME_BASE_ARGS));
assert.ok(fresh.includes("--start-fullscreen"));
assert.ok(fresh.includes("--window-size=1280,800"));
assert.ok(fresh.includes("--force-device-scale-factor=1.0"));
assert.ok(!fresh.includes("--kiosk"));

// 2. Idempotency: running twice produces identical string without duplicate flags
const twice = buildChromeLaunchOptions(fresh, {
  mode: "fullscreen",
  resolution: "1280x800",
  scale_factor: 1.0,
  start_url: "",
});
assert.equal(twice, fresh);

// 3. Switch to kiosk + URL + scale factor, preserving custom unrelated flag
const withCustom = `${DEFAULT_CHROME_BASE_ARGS} --enable-unsafe-webgpu --start-fullscreen --window-size=1280,800 https://old.example`;
const kiosk = buildChromeLaunchOptions(withCustom, {
  mode: "kiosk",
  resolution: "Native",
  scale_factor: 1.25,
  start_url: "https://www.google.com",
});
assert.ok(kiosk.includes("--enable-unsafe-webgpu"));
assert.ok(kiosk.includes("--kiosk"));
assert.ok(!kiosk.includes("--start-fullscreen"));
assert.ok(!kiosk.includes("--window-size="));
assert.ok(kiosk.includes("--force-device-scale-factor=1.25"));
assert.ok(kiosk.endsWith("https://www.google.com"));
assert.ok(!kiosk.includes("https://old.example"));

// 4. Button label formatting
assert.equal(formatButtonLabel("DECK:R5"), "R5");
assert.equal(formatButtonLabel("KEY:F13"), "Taste F13");
assert.equal(
  formatHotkeySummary({
    buttons: ["DECK:L4", "DECK:R4"],
    mode: "combo",
    hold_ms: 400,
    double_ms: 350,
    enabled: true,
  }),
  "L4 + R4 · Kombi"
);
assert.equal(
  formatHotkeySummary({
    buttons: ["DECK:L5"],
    mode: "single",
    hold_ms: 400,
    double_ms: 350,
    enabled: false,
  }),
  "Deaktiviert"
);

console.log("All TS utility assertions passed.");
