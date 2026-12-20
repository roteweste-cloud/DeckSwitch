"""Persistent settings storage for DeckSwitch."""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict, List

ALLOWED_HOTKEY_MODES = ("single", "double", "hold", "combo")
ALLOWED_CHROME_MODES = ("fullscreen", "kiosk")
ALLOWED_RESOLUTIONS = ("1280x800", "Native", "Default")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "version": 1,
    "switch_hotkey": {
        "buttons": ["DECK:R5"],
        "mode": "single",
        "hold_ms": 400,
        "double_ms": 350,
        "enabled": True,
    },
    "f11_hotkey": {
        "buttons": ["DECK:L5"],
        "mode": "single",
        "hold_ms": 400,
        "double_ms": 350,
        "enabled": False,
    },
    "f11_only_in_companion": True,
    "auto_screenshot_on_switch_to_companion": True,
    "companion_app_id": None,
    "companion_name": "Google Chrome",
    "chrome": {
        "mode": "fullscreen",
        "resolution": "1280x800",
        "scale_factor": 1.0,
        "start_url": "",
    },
}


def _clamp_int(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(maximum, parsed))


def _clamp_float(value: Any, minimum: float, maximum: float, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    return round(max(minimum, min(maximum, parsed)), 2)


def _normalize_buttons(raw: Any, fallback: List[str]) -> List[str]:
    if not isinstance(raw, list):
        return list(fallback)
    cleaned: List[str] = []
    for item in raw:
        if isinstance(item, str):
            token = item.strip()
            if token and token not in cleaned:
                cleaned.append(token)
        if len(cleaned) >= 2:
            break
    return cleaned


def _normalize_hotkey(raw: Any, default: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return copy.deepcopy(default)
    mode = raw.get("mode", default["mode"])
    if mode not in ALLOWED_HOTKEY_MODES:
        mode = default["mode"]
    buttons = _normalize_buttons(raw.get("buttons"), default["buttons"])
    if mode == "combo" and len(buttons) < 2:
        mode = "single"
    return {
        "buttons": buttons,
        "mode": mode,
        "hold_ms": _clamp_int(raw.get("hold_ms"), 150, 2000, default["hold_ms"]),
        "double_ms": _clamp_int(raw.get("double_ms"), 150, 800, default["double_ms"]),
        "enabled": bool(raw.get("enabled", default["enabled"])),
    }


def _normalize_chrome(raw: Any, default: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return copy.deepcopy(default)
    mode = raw.get("mode", default["mode"])
    if mode not in ALLOWED_CHROME_MODES:
        mode = default["mode"]
    resolution = raw.get("resolution", default["resolution"])
    if resolution not in ALLOWED_RESOLUTIONS:
        resolution = default["resolution"]
    start_url = raw.get("start_url", default["start_url"])
    if not isinstance(start_url, str):
        start_url = ""
    start_url = start_url.strip()
    return {
        "mode": mode,
        "resolution": resolution,
        "scale_factor": _clamp_float(raw.get("scale_factor"), 0.75, 2.0, default["scale_factor"]),
        "start_url": start_url,
    }


def sanitize_settings(raw: Any) -> Dict[str, Any]:
    """Return a validated copy of settings merged onto defaults."""
    base = copy.deepcopy(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return base

    companion_id = raw.get("companion_app_id", base["companion_app_id"])
    if companion_id is not None:
        try:
            companion_id = int(companion_id)
            if companion_id <= 0:
                companion_id = None
        except (TypeError, ValueError):
            companion_id = None

    companion_name = raw.get("companion_name", base["companion_name"])
    if not isinstance(companion_name, str) or not companion_name.strip():
        companion_name = base["companion_name"]

    return {
        "version": 1,
        "switch_hotkey": _normalize_hotkey(raw.get("switch_hotkey"), base["switch_hotkey"]),
        "f11_hotkey": _normalize_hotkey(raw.get("f11_hotkey"), base["f11_hotkey"]),
        "f11_only_in_companion": bool(raw.get("f11_only_in_companion", base["f11_only_in_companion"])),
        "auto_screenshot_on_switch_to_companion": bool(
            raw.get("auto_screenshot_on_switch_to_companion", base["auto_screenshot_on_switch_to_companion"])
        ),
        "companion_app_id": companion_id,
        "companion_name": companion_name.strip(),
        "chrome": _normalize_chrome(raw.get("chrome"), base["chrome"]),
    }


class SettingsStore:
    """Atomic JSON settings persistence inside Decky's settings directory."""

    def __init__(self, settings_dir: str, filename: str = "settings.json") -> None:
        self.settings_dir = settings_dir
        self.path = os.path.join(settings_dir, filename)
        self._data: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)

    def load(self) -> Dict[str, Any]:
        if not os.path.exists(self.path):
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
            return copy.deepcopy(self._data)
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
            self._data = sanitize_settings(parsed)
        except (OSError, json.JSONDecodeError):
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
        return copy.deepcopy(self._data)

    def save(self, new_settings: Dict[str, Any]) -> Dict[str, Any]:
        os.makedirs(self.settings_dir, exist_ok=True)
        merged = copy.deepcopy(self._data)
        if isinstance(new_settings, dict):
            for key, value in new_settings.items():
                if key in ("switch_hotkey", "f11_hotkey", "chrome") and isinstance(value, dict):
                    merged[key] = {**merged.get(key, {}), **value}
                else:
                    merged[key] = value
        self._data = sanitize_settings(merged)
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, self.path)
        return copy.deepcopy(self._data)

    def get(self) -> Dict[str, Any]:
        return copy.deepcopy(self._data)
