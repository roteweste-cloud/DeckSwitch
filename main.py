"""DeckSwitch Decky Loader backend entrypoint."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from typing import Any, Dict, Optional

# Ensure local py_modules is importable even outside Decky's wrapper
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
_PY_MODULES = os.path.join(_PLUGIN_DIR, "py_modules")
if os.path.isdir(_PY_MODULES) and _PY_MODULES not in sys.path:
    sys.path.insert(0, _PY_MODULES)

import decky  # type: ignore[import-not-found]

from deckswitch.evdev_reader import EvdevReader
from deckswitch.hid_reader import SteamDeckHidReader
from deckswitch.hotkey_engine import HotkeyEngine
from deckswitch.screenshot_clipboard import ScreenshotClipboardManager
from deckswitch.settings import SettingsStore
from deckswitch.uinput_keys import UInputKeyboard

CHROME_FLATPAK_ID = "com.google.Chrome"


def _chrome_desktop_candidates() -> list[str]:
    home = getattr(decky, "DECKY_USER_HOME", os.path.expanduser("~"))
    return [
        f"/var/lib/flatpak/exports/share/applications/{CHROME_FLATPAK_ID}.desktop",
        os.path.join(home, ".local", "share", "flatpak", "exports", "share", "applications", f"{CHROME_FLATPAK_ID}.desktop"),
    ]


class Plugin:
    """Main Decky plugin class exposed to `@decky/api` `callable(...)` methods."""

    def __init__(self) -> None:
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.settings_store: Optional[SettingsStore] = None
        self.hotkey_engine: Optional[HotkeyEngine] = None
        self.hid_reader: Optional[SteamDeckHidReader] = None
        self.evdev_reader: Optional[EvdevReader] = None
        self.uinput_kb: Optional[UInputKeyboard] = None
        self.screenshot_mgr: Optional[ScreenshotClipboardManager] = None
        self._tick_task: Optional[asyncio.Task[None]] = None

    def _emit_threadsafe(self, event: str, *args: Any) -> None:
        if not self.loop or self.loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(decky.emit(event, *args), self.loop)

    def _on_action(self, action: str) -> None:
        if action == "f11":
            # Execute F11 emission right from the backend for lowest latency
            if self.uinput_kb:
                self.uinput_kb.send_f11()
            return
        self._emit_threadsafe("deckswitch:trigger", action)

    def _on_recorded(self, payload: Dict[str, Any]) -> None:
        self._emit_threadsafe("deckswitch:recorded", payload)

    def _on_button(self, button_id: str, pressed: bool) -> None:
        if self.hotkey_engine:
            self.hotkey_engine.handle_button(button_id, pressed)

    async def _tick_loop(self) -> None:
        try:
            while True:
                if self.hotkey_engine:
                    self.hotkey_engine.tick()
                await asyncio.sleep(0.04)
        except asyncio.CancelledError:
            return

    async def _main(self) -> None:
        self.loop = asyncio.get_running_loop()
        settings_dir = getattr(decky, "DECKY_PLUGIN_SETTINGS_DIR", os.path.join(_PLUGIN_DIR, "settings"))
        self.settings_store = SettingsStore(settings_dir)
        loaded = self.settings_store.load()

        self.uinput_kb = UInputKeyboard(logger=decky.logger)
        self.uinput_kb.open()

        deck_user = getattr(decky, "DECKY_USER", None)
        self.screenshot_mgr = ScreenshotClipboardManager(preferred_user=deck_user, logger=decky.logger)

        self.hotkey_engine = HotkeyEngine(
            settings=loaded,
            on_action=self._on_action,
            on_recorded=self._on_recorded,
        )

        self.hid_reader = SteamDeckHidReader(on_button=self._on_button, logger=decky.logger)
        self.evdev_reader = EvdevReader(on_button=self._on_button, logger=decky.logger)
        self.hid_reader.start()
        self.evdev_reader.start()

        self._tick_task = self.loop.create_task(self._tick_loop())
        decky.logger.info("DeckSwitch Backend gestartet (settings=%s)", settings_dir)

    async def _unload(self) -> None:
        if self._tick_task:
            self._tick_task.cancel()
            try:
                await self._tick_task
            except asyncio.CancelledError:
                pass
            self._tick_task = None

        if self.hid_reader:
            self.hid_reader.stop()
        if self.evdev_reader:
            self.evdev_reader.stop()
        if self.uinput_kb:
            self.uinput_kb.close()
        if self.screenshot_mgr:
            self.screenshot_mgr.close()
        decky.logger.info("DeckSwitch Backend entladen.")

    async def _uninstall(self) -> None:
        await self._unload()

    async def get_settings(self) -> Dict[str, Any]:
        if not self.settings_store:
            return {}
        return self.settings_store.get()

    async def save_settings(self, new_settings: Dict[str, Any]) -> Dict[str, Any]:
        if not self.settings_store:
            return {}
        updated = self.settings_store.save(new_settings)
        if self.hotkey_engine:
            self.hotkey_engine.update_settings(updated)
        return updated

    async def start_recording(self, target: str) -> bool:
        if not self.hotkey_engine:
            return False
        return self.hotkey_engine.start_recording(target)

    async def stop_recording(self) -> bool:
        if not self.hotkey_engine:
            return False
        return self.hotkey_engine.stop_recording()

    async def send_f11(self) -> bool:
        if not self.uinput_kb:
            return False
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.uinput_kb.send_f11)

    async def capture_screenshot_to_clipboard(self) -> Dict[str, Any]:
        if not self.screenshot_mgr:
            return {
                "ok": False,
                "method": None,
                "width": 0,
                "height": 0,
                "bytes": 0,
                "displays": [],
                "error": "Screenshot-Manager nicht initialisiert",
            }
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.screenshot_mgr.capture_to_clipboard)

    async def set_active_app_state(self, is_companion_focused: bool) -> None:
        if self.hotkey_engine:
            self.hotkey_engine.set_companion_focused(is_companion_focused)

    async def get_input_status(self) -> Dict[str, Any]:
        return {
            "hid": self.hid_reader.status if self.hid_reader else {"connected": False, "device": None, "error": "Nicht aktiv"},
            "evdev": self.evdev_reader.status if self.evdev_reader else {"count": 0, "devices": []},
            "uinput": self.uinput_kb.status if self.uinput_kb else {"ready": False, "error": "Nicht aktiv"},
            "screenshot": self.screenshot_mgr.status if self.screenshot_mgr else {
                "ready": False,
                "last_ok": None,
                "last_method": None,
                "last_size": None,
                "last_bytes": 0,
                "last_displays": [],
                "last_error": "Nicht aktiv",
                "timestamp": 0.0,
            },
        }

    async def check_chrome_flatpak(self) -> Dict[str, Any]:
        installed = False
        desktop_path: Optional[str] = None
        for candidate in _chrome_desktop_candidates():
            if os.path.exists(candidate):
                installed = True
                desktop_path = candidate
                break

        if not installed:
            try:
                proc = subprocess.run(
                    ["flatpak", "info", CHROME_FLATPAK_ID],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                    check=False,
                )
                installed = proc.returncode == 0
            except (OSError, subprocess.SubprocessError):
                installed = False

        return {
            "installed": installed,
            "flatpak_id": CHROME_FLATPAK_ID,
            "desktop_path": desktop_path,
            "exe_path": "/usr/bin/flatpak",
            "start_dir": "/usr/bin",
            "base_launch_options": f"run --branch=stable --arch=x86_64 --command=/app/bin/chrome --file-forwarding {CHROME_FLATPAK_ID} @@u @@",
        }
