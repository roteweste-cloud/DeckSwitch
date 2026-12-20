import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))

from deckswitch.settings import DEFAULT_SETTINGS, SettingsStore, sanitize_settings


class TestSettings(unittest.TestCase):
    def test_sanitize_clamps_and_defaults(self) -> None:
        cleaned = sanitize_settings(
            {
                "switch_hotkey": {
                    "buttons": ["DECK:R5", "DECK:R5", "DECK:L4", "DECK:A"],
                    "mode": "bogus",
                    "hold_ms": 99999,
                    "double_ms": 10,
                },
                "chrome": {
                    "mode": "kiosk",
                    "resolution": "4k",
                    "scale_factor": 5.0,
                    "start_url": "  https://example.com  ",
                },
                "companion_app_id": -5,
            }
        )
        self.assertEqual(cleaned["switch_hotkey"]["buttons"], ["DECK:R5", "DECK:L4"])
        self.assertEqual(cleaned["switch_hotkey"]["mode"], "single")
        self.assertEqual(cleaned["switch_hotkey"]["hold_ms"], 2000)
        self.assertEqual(cleaned["switch_hotkey"]["double_ms"], 150)
        self.assertEqual(cleaned["chrome"]["mode"], "kiosk")
        self.assertEqual(cleaned["chrome"]["resolution"], "1280x800")
        self.assertEqual(cleaned["chrome"]["scale_factor"], 2.0)
        self.assertEqual(cleaned["chrome"]["start_url"], "https://example.com")
        self.assertIsNone(cleaned["companion_app_id"])
        self.assertTrue(cleaned["auto_screenshot_on_switch_to_companion"])

    def test_auto_screenshot_setting_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp)
            self.assertTrue(store.load()["auto_screenshot_on_switch_to_companion"])
            store.save({"auto_screenshot_on_switch_to_companion": False})
            reloaded = SettingsStore(tmp).load()
            self.assertFalse(reloaded["auto_screenshot_on_switch_to_companion"])

    def test_atomic_save_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SettingsStore(tmp)
            self.assertEqual(store.load(), DEFAULT_SETTINGS)
            store.save({"switch_hotkey": {"buttons": ["DECK:L4", "DECK:R4"], "mode": "combo"}})
            reloaded = SettingsStore(tmp).load()
            self.assertEqual(reloaded["switch_hotkey"]["buttons"], ["DECK:L4", "DECK:R4"])
            self.assertEqual(reloaded["switch_hotkey"]["mode"], "combo")
            # Untouched nested field preserved
            self.assertEqual(reloaded["switch_hotkey"]["hold_ms"], DEFAULT_SETTINGS["switch_hotkey"]["hold_ms"])


if __name__ == "__main__":
    unittest.main()
