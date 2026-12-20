import type { ChromeConfig } from "../types";

export const DEFAULT_CHROME_BASE_ARGS =
  "run --branch=stable --arch=x86_64 --command=/app/bin/chrome --file-forwarding com.google.Chrome @@u @@";

/**
 * Split a launch-options string into tokens while preserving double-quoted segments.
 */
export function tokenizeLaunchOptions(input: string): string[] {
  const tokens: string[] = [];
  const regex = /"([^"\\]*(?:\\.[^"\\]*)*)"|'([^'\\]*(?:\\.[^'\\]*)*)'|\S+/g;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(input)) !== null) {
    if (match[1] !== undefined) {
      tokens.push(match[1]);
    } else if (match[2] !== undefined) {
      tokens.push(match[2]);
    } else {
      tokens.push(match[0]);
    }
  }
  return tokens;
}

function isManagedFlag(token: string): boolean {
  if (
    token === "--start-fullscreen" ||
    token === "--kiosk" ||
    token === "--no-first-run" ||
    token === "--no-default-browser-check" ||
    token === "--disable-features=TranslateUI"
  ) {
    return true;
  }
  if (
    token.startsWith("--window-size=") ||
    token.startsWith("--force-device-scale-factor=") ||
    token.startsWith("--window-position=")
  ) {
    return true;
  }
  return false;
}

function formatScaleFactor(scale: number): string {
  const clamped = Math.max(0.75, Math.min(2.0, Number.isFinite(scale) ? scale : 1.0));
  const rounded = Math.round(clamped * 100) / 100;
  return Number.isInteger(rounded) ? rounded.toFixed(1) : String(rounded);
}

function parseWindowSize(resolution: ChromeConfig["resolution"]): string | null {
  if (resolution === "1280x800") {
    return "1280,800";
  }
  return null;
}

/**
 * Build idempotent Flatpak Chrome launch options for true fullscreen or kiosk mode.
 * Preserves existing Flatpak prefix tokens and unrelated custom flags.
 */
export function buildChromeLaunchOptions(
  existingOptions: string,
  config: ChromeConfig,
  baseFallback: string = DEFAULT_CHROME_BASE_ARGS
): string {
  const source = existingOptions.trim().length > 0 ? existingOptions : baseFallback;
  const rawTokens = tokenizeLaunchOptions(source);
  const startUrl = config.start_url.trim();

  // Strip managed flags and any previously injected trailing HTTP(S) start URL when we replace it
  const preserved: string[] = [];
  for (let i = 0; i < rawTokens.length; i += 1) {
    const token = rawTokens[i];
    if (isManagedFlag(token)) {
      continue;
    }
    if (token === "--window-size" || token === "--force-device-scale-factor") {
      i += 1;
      continue;
    }
    // Remove bare URLs if the user configured an explicit start_url or switched away from kiosk
    if (/^https?:\/\//i.test(token)) {
      continue;
    }
    preserved.push(token);
  }

  const managedFlags: string[] = [];
  if (config.mode === "kiosk") {
    managedFlags.push("--kiosk");
  } else {
    managedFlags.push("--start-fullscreen");
  }

  const windowSize = parseWindowSize(config.resolution);
  if (windowSize) {
    managedFlags.push(`--window-size=${windowSize}`);
  }

  managedFlags.push(`--force-device-scale-factor=${formatScaleFactor(config.scale_factor)}`);
  managedFlags.push("--no-first-run");
  managedFlags.push("--no-default-browser-check");
  managedFlags.push("--disable-features=TranslateUI");

  const finalTokens = [...preserved, ...managedFlags];
  if (startUrl.length > 0) {
    finalTokens.push(startUrl);
  }

  return finalTokens.join(" ");
}
