"""Deterministic hotkey state machine supporting single, double, hold, combo, and recording."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

PROTECTED_SINGLE_BUTTONS = frozenset({"DECK:STEAM", "DECK:QAM", "EXT:BTN_MODE"})
DEBOUNCE_S = 0.20


class _BindingState:
    def __init__(self, action: str) -> None:
        self.action = action
        self.last_fire_at: float = -10.0
        self.last_tap_at: float = -10.0
        self.hold_due_at: Optional[float] = None
        self.hold_fired: bool = False
        self.combo_armed: bool = True

    def reset_transient(self) -> None:
        self.last_tap_at = -10.0
        self.hold_due_at = None
        self.hold_fired = False
        self.combo_armed = True


class HotkeyEngine:
    """Thread-safe state machine translating raw button edges into actions."""

    def __init__(
        self,
        settings: Dict[str, Any],
        on_action: Callable[[str], None],
        on_recorded: Callable[[Dict[str, Any]], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._on_action = on_action
        self._on_recorded = on_recorded

        self._settings: Dict[str, Any] = settings
        self._pressed: Set[str] = set()
        self._states: Dict[str, _BindingState] = {
            "switch": _BindingState("switch"),
            "f11": _BindingState("f11"),
        }
        self._is_companion_focused: bool = False

        # Recording state
        self._recording_target: Optional[str] = None
        self._recording_deadline: float = 0.0
        self._recorded_buttons: List[str] = []
        self._suppress_until_release: bool = False

    def update_settings(self, settings: Dict[str, Any]) -> None:
        with self._lock:
            self._settings = settings
            for st in self._states.values():
                st.reset_transient()

    def set_companion_focused(self, is_focused: bool) -> None:
        with self._lock:
            self._is_companion_focused = bool(is_focused)

    def start_recording(self, target: str, timeout_s: float = 10.0) -> bool:
        if target not in ("switch", "f11"):
            return False
        with self._lock:
            self._recording_target = target
            self._recording_deadline = self._clock() + max(2.0, timeout_s)
            self._recorded_buttons = []
            self._suppress_until_release = bool(self._pressed)
            for st in self._states.values():
                st.reset_transient()
        return True

    def stop_recording(self) -> bool:
        with self._lock:
            was_recording = self._recording_target is not None
            self._recording_target = None
            self._recorded_buttons = []
            self._suppress_until_release = bool(self._pressed)
        return was_recording

    def handle_button(self, button_id: str, pressed: bool) -> None:
        actions_to_fire: List[str] = []
        recorded_payload: Optional[Dict[str, Any]] = None
        now = self._clock()

        with self._lock:
            was_pressed = button_id in self._pressed
            if pressed:
                self._pressed.add(button_id)
            else:
                self._pressed.discard(button_id)

            if was_pressed == pressed:
                return

            if self._recording_target is not None:
                if self._suppress_until_release:
                    if not self._pressed:
                        self._suppress_until_release = False
                    return
                recorded_payload = self._process_recording_edge(button_id, pressed)
            elif self._suppress_until_release:
                if not self._pressed:
                    self._suppress_until_release = False
                return
            else:
                for action in ("switch", "f11"):
                    if self._process_binding_edge(action, button_id, pressed, now):
                        actions_to_fire.append(action)

        if recorded_payload is not None:
            self._on_recorded(recorded_payload)
        for action in actions_to_fire:
            self._on_action(action)

    def tick(self) -> None:
        actions_to_fire: List[str] = []
        recorded_payload: Optional[Dict[str, Any]] = None
        now = self._clock()

        with self._lock:
            if self._recording_target is not None:
                if now >= self._recording_deadline:
                    target = self._recording_target
                    self._recording_target = None
                    self._recorded_buttons = []
                    self._suppress_until_release = bool(self._pressed)
                    recorded_payload = {
                        "target": target,
                        "ok": False,
                        "reason": "timeout",
                    }
            elif not self._suppress_until_release:
                for action in ("switch", "f11"):
                    binding = self._get_binding(action)
                    if not binding or not binding.get("enabled"):
                        continue
                    if binding.get("mode") != "hold":
                        continue
                    if not self._is_action_allowed(action):
                        continue
                    st = self._states[action]
                    if st.hold_due_at is not None and not st.hold_fired and now >= st.hold_due_at:
                        st.hold_fired = True
                        st.last_fire_at = now
                        actions_to_fire.append(action)

        if recorded_payload is not None:
            self._on_recorded(recorded_payload)
        for action in actions_to_fire:
            self._on_action(action)

    def _get_binding(self, action: str) -> Optional[Dict[str, Any]]:
        key = "switch_hotkey" if action == "switch" else "f11_hotkey"
        val = self._settings.get(key)
        return val if isinstance(val, dict) else None

    def _is_action_allowed(self, action: str) -> bool:
        if action == "f11" and self._settings.get("f11_only_in_companion", True):
            return self._is_companion_focused
        return True

    def _process_recording_edge(self, button_id: str, pressed: bool) -> Optional[Dict[str, Any]]:
        target = self._recording_target
        if target is None:
            return None

        if pressed:
            if button_id not in self._recorded_buttons:
                self._recorded_buttons.append(button_id)
            if len(self._recorded_buttons) >= 2:
                pair = self._recorded_buttons[:2]
                self._recording_target = None
                self._recorded_buttons = []
                self._suppress_until_release = True
                return {
                    "target": target,
                    "ok": True,
                    "buttons": pair,
                    "mode": "combo",
                }
            return None

        # On release: if exactly one button was captured and nothing else is held, finalize
        if len(self._recorded_buttons) == 1 and not self._pressed:
            btn = self._recorded_buttons[0]
            self._recording_target = None
            self._recorded_buttons = []
            self._suppress_until_release = False
            if btn in PROTECTED_SINGLE_BUTTONS:
                return {
                    "target": target,
                    "ok": False,
                    "reason": "protected",
                    "button": btn,
                }
            return {
                "target": target,
                "ok": True,
                "buttons": [btn],
                "mode": "single",
            }
        return None

    def _process_binding_edge(self, action: str, button_id: str, pressed: bool, now: float) -> bool:
        binding = self._get_binding(action)
        if not binding or not binding.get("enabled"):
            return False
        buttons: List[str] = list(binding.get("buttons") or [])
        if not buttons:
            return False

        mode: str = binding.get("mode", "single")
        st = self._states[action]

        if mode == "combo":
            target_set = set(buttons[:2])
            if len(target_set) < 2:
                return False
            all_down = target_set.issubset(self._pressed)
            if not all_down:
                st.combo_armed = True
                return False
            if st.combo_armed and pressed and button_id in target_set:
                if not self._is_action_allowed(action):
                    return False
                if (now - st.last_fire_at) < DEBOUNCE_S:
                    return False
                st.combo_armed = False
                st.last_fire_at = now
                return True
            return False

        target_btn = buttons[0]
        if button_id != target_btn:
            return False

        if mode == "single":
            if pressed and self._is_action_allowed(action) and (now - st.last_fire_at) >= DEBOUNCE_S:
                st.last_fire_at = now
                return True
            return False

        if mode == "double":
            if not pressed:
                return False
            double_s = float(binding.get("double_ms", 350)) / 1000.0
            if (now - st.last_tap_at) <= double_s:
                st.last_tap_at = -10.0
                if self._is_action_allowed(action) and (now - st.last_fire_at) >= DEBOUNCE_S:
                    st.last_fire_at = now
                    return True
                return False
            st.last_tap_at = now
            return False

        if mode == "hold":
            if pressed:
                hold_s = float(binding.get("hold_ms", 400)) / 1000.0
                st.hold_due_at = now + hold_s
                st.hold_fired = False
            else:
                st.hold_due_at = None
                st.hold_fired = False
            return False

        return False
