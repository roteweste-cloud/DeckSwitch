import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))

from deckswitch.hotkey_engine import HotkeyEngine
from deckswitch.settings import DEFAULT_SETTINGS


class FakeClock:
    def __init__(self) -> None:
        self.now = 10.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestHotkeyEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.actions: list[str] = []
        self.recorded: list[dict] = []
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.engine = HotkeyEngine(
            settings=self.settings,
            on_action=self.actions.append,
            on_recorded=self.recorded.append,
            clock=self.clock,
        )

    def test_single_mode_and_debounce(self) -> None:
        self.engine.handle_button("DECK:R5", True)
        self.engine.handle_button("DECK:R5", False)
        self.assertEqual(self.actions, ["switch"])

        # Rapid bounce within 200ms ignored
        self.clock.advance(0.10)
        self.engine.handle_button("DECK:R5", True)
        self.engine.handle_button("DECK:R5", False)
        self.assertEqual(self.actions, ["switch"])

        # After cooldown fires again
        self.clock.advance(0.25)
        self.engine.handle_button("DECK:R5", True)
        self.assertEqual(self.actions, ["switch", "switch"])

    def test_double_tap_mode(self) -> None:
        self.settings["switch_hotkey"].update({"buttons": ["DECK:L5"], "mode": "double", "double_ms": 350})
        self.engine.update_settings(self.settings)

        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, [])

        self.clock.advance(0.20)
        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, ["switch"])

        # A third quick tap should NOT re-fire double-tap
        self.clock.advance(0.20)
        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, ["switch"])

        # Slow gap resets
        self.clock.advance(0.60)
        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, ["switch"])

    def test_hold_mode(self) -> None:
        self.settings["switch_hotkey"].update({"buttons": ["DECK:R4"], "mode": "hold", "hold_ms": 400})
        self.engine.update_settings(self.settings)

        # Short press cancelled
        self.engine.handle_button("DECK:R4", True)
        self.clock.advance(0.25)
        self.engine.tick()
        self.engine.handle_button("DECK:R4", False)
        self.clock.advance(0.30)
        self.engine.tick()
        self.assertEqual(self.actions, [])

        # Full hold fires exactly once
        self.engine.handle_button("DECK:R4", True)
        self.clock.advance(0.45)
        self.engine.tick()
        self.clock.advance(0.50)
        self.engine.tick()
        self.assertEqual(self.actions, ["switch"])
        self.engine.handle_button("DECK:R4", False)

    def test_combo_mode(self) -> None:
        self.settings["switch_hotkey"].update({"buttons": ["DECK:L4", "DECK:R4"], "mode": "combo"})
        self.engine.update_settings(self.settings)

        self.engine.handle_button("DECK:L4", True)
        self.assertEqual(self.actions, [])
        self.engine.handle_button("DECK:R4", True)
        self.assertEqual(self.actions, ["switch"])

        # Re-pressing doesn't re-fire while held
        self.engine.handle_button("DECK:R4", False)
        self.clock.advance(0.30)
        self.engine.handle_button("DECK:R4", True)
        self.assertEqual(self.actions, ["switch", "switch"])

    def test_f11_only_in_companion_filter(self) -> None:
        self.settings["f11_hotkey"].update({"buttons": ["DECK:L5"], "mode": "single", "enabled": True})
        self.settings["f11_only_in_companion"] = True
        self.engine.update_settings(self.settings)

        # Not in companion -> ignored
        self.engine.set_companion_focused(False)
        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, [])

        # In companion -> fires
        self.engine.set_companion_focused(True)
        self.clock.advance(0.30)
        self.engine.handle_button("DECK:L5", True)
        self.engine.handle_button("DECK:L5", False)
        self.assertEqual(self.actions, ["f11"])

    def test_recording_single_combo_protected_and_timeout(self) -> None:
        # Single button recording
        self.assertTrue(self.engine.start_recording("switch"))
        self.engine.handle_button("EXT:BTN_TR", True)
        self.engine.handle_button("EXT:BTN_TR", False)
        self.assertEqual(
            self.recorded[-1],
            {"target": "switch", "ok": True, "buttons": ["EXT:BTN_TR"], "mode": "single"},
        )
        self.assertEqual(self.actions, [])

        # Two-button combo recording (even with STEAM button allowed as combo!)
        self.assertTrue(self.engine.start_recording("switch"))
        self.engine.handle_button("DECK:STEAM", True)
        self.engine.handle_button("DECK:R5", True)
        self.assertEqual(
            self.recorded[-1],
            {"target": "switch", "ok": True, "buttons": ["DECK:STEAM", "DECK:R5"], "mode": "combo"},
        )
        # Releasing recorded combo buttons must NOT trigger switch
        self.engine.handle_button("DECK:STEAM", False)
        self.engine.handle_button("DECK:R5", False)
        self.assertEqual(self.actions, [])

        # Single protected button rejected
        self.assertTrue(self.engine.start_recording("f11"))
        self.engine.handle_button("DECK:QAM", True)
        self.engine.handle_button("DECK:QAM", False)
        self.assertEqual(
            self.recorded[-1],
            {"target": "f11", "ok": False, "reason": "protected", "button": "DECK:QAM"},
        )

        # Timeout
        self.assertTrue(self.engine.start_recording("switch", timeout_s=5.0))
        self.clock.advance(5.1)
        self.engine.tick()
        self.assertEqual(self.recorded[-1], {"target": "switch", "ok": False, "reason": "timeout"})


if __name__ == "__main__":
    unittest.main()
