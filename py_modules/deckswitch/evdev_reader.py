"""Pure-Python Linux evdev reader for external controllers and keyboards."""

from __future__ import annotations

import logging
import os
import select
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set, Tuple

# Linux x86_64 `struct input_event`: timeval (2 * int64), type (u16), code (u16), value (s32)
INPUT_EVENT_STRUCT = struct.Struct("<qqHHi")
INPUT_EVENT_SIZE = INPUT_EVENT_STRUCT.size

EV_KEY = 0x01
VIRTUAL_KEYBOARD_NAME = "DeckSwitch Virtual Keyboard"

# Valve internal devices to skip (handled via hid_reader or duplicate virtual XInput)
SKIP_VENDOR_PRODUCTS: Set[Tuple[str, str]] = {
    ("28de", "1205"),  # Steam Deck raw interface (read via hidraw)
    ("28de", "11ff"),  # Steam Virtual Gamepad (XInput duplicate)
}

KEY_NAMES: Dict[int, str] = {
    1: "ESC",
    2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8", 10: "9", 11: "0",
    12: "MINUS", 13: "EQUAL", 14: "BACKSPACE", 15: "TAB",
    16: "Q", 17: "W", 18: "E", 19: "R", 20: "T", 21: "Y", 22: "U", 23: "I", 24: "O", 25: "P",
    28: "ENTER", 29: "LCTRL",
    30: "A", 31: "S", 32: "D", 33: "F", 34: "G", 35: "H", 36: "J", 37: "K", 38: "L",
    42: "LSHIFT",
    44: "Z", 45: "X", 46: "C", 47: "V", 48: "B", 49: "N", 50: "M",
    54: "RSHIFT", 56: "LALT", 57: "SPACE", 58: "CAPSLOCK",
    59: "F1", 60: "F2", 61: "F3", 62: "F4", 63: "F5", 64: "F6",
    65: "F7", 66: "F8", 67: "F9", 68: "F10", 87: "F11", 88: "F12",
    97: "RCTRL", 100: "RALT", 102: "HOME", 103: "UP", 104: "PGUP",
    105: "LEFT", 106: "RIGHT", 107: "END", 108: "DOWN", 109: "PGDN",
    110: "INSERT", 111: "DELETE",
    125: "LMETA", 126: "RMETA",
    183: "F13", 184: "F14", 185: "F15", 186: "F16", 187: "F17", 188: "F18",
    189: "F19", 190: "F20", 191: "F21", 192: "F22", 193: "F23", 194: "F24",
    # Gamepad buttons (linux/input-event-codes.h)
    0x130: "BTN_SOUTH",
    0x131: "BTN_EAST",
    0x132: "BTN_C",
    0x133: "BTN_NORTH",
    0x134: "BTN_WEST",
    0x135: "BTN_Z",
    0x136: "BTN_TL",
    0x137: "BTN_TR",
    0x138: "BTN_TL2",
    0x139: "BTN_TR2",
    0x13A: "BTN_SELECT",
    0x13B: "BTN_START",
    0x13C: "BTN_MODE",
    0x13D: "BTN_THUMBL",
    0x13E: "BTN_THUMBR",
    0x220: "BTN_DPAD_UP",
    0x221: "BTN_DPAD_DOWN",
    0x222: "BTN_DPAD_LEFT",
    0x223: "BTN_DPAD_RIGHT",
    0x2C0: "BTN_TRIGGER_HAPPY1",
    0x2C1: "BTN_TRIGGER_HAPPY2",
    0x2C2: "BTN_TRIGGER_HAPPY3",
    0x2C3: "BTN_TRIGGER_HAPPY4",
    0x2C4: "BTN_TRIGGER_HAPPY5",
    0x2C5: "BTN_TRIGGER_HAPPY6",
}


@dataclass(frozen=True)
class DeviceMeta:
    path: str
    name: str
    vendor: str
    product: str
    phys: str
    has_ev_key: bool
    is_keyboard: bool
    is_gamepad: bool


def parse_input_event(raw: bytes) -> Optional[Tuple[int, int, int]]:
    """Decode one 24-byte Linux x86_64 `input_event` into `(ev_type, code, value)`."""
    if len(raw) != INPUT_EVENT_SIZE:
        return None
    _, _, ev_type, code, value = INPUT_EVENT_STRUCT.unpack(raw)
    return ev_type, code, value


def parse_capability_mask(hex_words_str: str) -> int:
    """Convert a sysfs capability bitmap line (space-separated 64-bit hex words) to an int."""
    words = hex_words_str.strip().split()
    mask = 0
    for idx, word in enumerate(reversed(words)):
        try:
            mask |= int(word, 16) << (64 * idx)
        except ValueError:
            continue
    return mask


def has_any_bit(mask: int, codes: Tuple[int, ...]) -> bool:
    return any((mask & (1 << code)) != 0 for code in codes)


def format_evdev_button(code: int) -> Optional[str]:
    """Normalize an evdev key/button code to a DeckSwitch button ID."""
    # Ignore mouse clicks (BTN_LEFT..BTN_TASK: 0x110..0x117) and system power buttons
    if 0x110 <= code <= 0x11F:
        return None
    if code in (113, 114, 115, 116, 142, 143, 152):  # mute/vol/power/sleep/wakeup
        return None
    if 0x120 <= code <= 0x2FF:
        name = KEY_NAMES.get(code, f"BTN_{code:X}")
        return f"EXT:{name}"
    if 1 <= code <= 248:
        name = KEY_NAMES.get(code, f"KEY_{code}")
        return f"KEY:{name}"
    return None


def should_monitor_device(meta: DeviceMeta) -> bool:
    """Return True if an evdev node should be read for hotkeys."""
    if not meta.has_ev_key:
        return False
    if meta.name.strip() == VIRTUAL_KEYBOARD_NAME:
        return False
    if (meta.vendor.lower(), meta.product.lower()) in SKIP_VENDOR_PRODUCTS:
        return False
    lower_name = meta.name.lower()
    if "steam virtual gamepad" in lower_name:
        return False
    # Accept keyboards (incl. Steam Input virtual keyboard for F13-F24 bindings) and gamepads
    return meta.is_keyboard or meta.is_gamepad


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def discover_evdev_devices(
    sysfs_root: str = "/sys/class/input",
    dev_root: str = "/dev/input",
) -> List[DeviceMeta]:
    """Inspect `/sys/class/input/event*` and return all eligible external devices."""
    if not os.path.isdir(sysfs_root):
        return []

    found: List[DeviceMeta] = []
    try:
        entries = sorted(os.listdir(sysfs_root))
    except OSError:
        return []

    kb_probe_codes = (30, 57, 59, 87, 183)  # KEY_A, KEY_SPACE, KEY_F1, KEY_F11, KEY_F13
    pad_probe_codes = (0x130, 0x131, 0x133, 0x134, 0x136, 0x137)  # A, B, X, Y, L1, R1

    for entry in entries:
        if not entry.startswith("event"):
            continue
        dev_dir = os.path.join(sysfs_root, entry, "device")
        ev_mask = parse_capability_mask(_read_text(os.path.join(dev_dir, "capabilities", "ev")))
        key_mask = parse_capability_mask(_read_text(os.path.join(dev_dir, "capabilities", "key")))
        meta = DeviceMeta(
            path=os.path.join(dev_root, entry),
            name=_read_text(os.path.join(dev_dir, "name")),
            vendor=_read_text(os.path.join(dev_dir, "id", "vendor")),
            product=_read_text(os.path.join(dev_dir, "id", "product")),
            phys=_read_text(os.path.join(dev_dir, "phys")),
            has_ev_key=(ev_mask & (1 << EV_KEY)) != 0,
            is_keyboard=has_any_bit(key_mask, kb_probe_codes),
            is_gamepad=has_any_bit(key_mask, pad_probe_codes),
        )
        if should_monitor_device(meta):
            found.append(meta)
    return found


class EvdevReader:
    """Background thread monitoring external controllers and keyboards via `/dev/input/event*`."""

    def __init__(
        self,
        on_button: Callable[[str, bool], None],
        logger: Optional[logging.Logger] = None,
        rescan_interval_s: float = 4.0,
    ) -> None:
        self._on_button = on_button
        self._logger = logger or logging.getLogger("deckswitch.evdev")
        self._rescan_interval_s = rescan_interval_s
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._device_names: List[str] = []

    @property
    def status(self) -> Dict[str, object]:
        return {
            "count": len(self._device_names),
            "devices": list(self._device_names),
        }

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="deckswitch-evdev", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._device_names = []

    def _run(self) -> None:
        # fd -> (meta, pressed_buttons)
        open_fds: Dict[int, Tuple[DeviceMeta, Set[str]]] = {}
        open_paths: Dict[str, int] = {}
        last_scan = 0.0

        def _close_fd(fd: int) -> None:
            entry = open_fds.pop(fd, None)
            if entry:
                meta, pressed = entry
                open_paths.pop(meta.path, None)
                for btn in list(pressed):
                    self._on_button(btn, False)
            try:
                os.close(fd)
            except OSError:
                pass
            self._device_names = [m.name or m.path for m, _ in open_fds.values()]

        def _scan() -> None:
            discovered = discover_evdev_devices()
            wanted_paths = {m.path for m in discovered}
            for stale_path in list(open_paths.keys()):
                if stale_path not in wanted_paths:
                    _close_fd(open_paths[stale_path])

            flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
            for meta in discovered:
                if meta.path in open_paths:
                    continue
                try:
                    fd = os.open(meta.path, flags)
                except OSError:
                    continue
                open_fds[fd] = (meta, set())
                open_paths[meta.path] = fd
                self._logger.info("Externes Eingabegerät verbunden: %s (%s)", meta.name, meta.path)
            self._device_names = [m.name or m.path for m, _ in open_fds.values()]

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if (now - last_scan) >= self._rescan_interval_s:
                    last_scan = now
                    _scan()

                if not open_fds:
                    self._stop_event.wait(0.5)
                    continue

                try:
                    readable, _, _ = select.select(list(open_fds.keys()), [], [], 0.25)
                except (OSError, ValueError):
                    last_scan = 0.0
                    self._stop_event.wait(0.25)
                    continue

                for fd in readable:
                    entry = open_fds.get(fd)
                    if not entry:
                        continue
                    _, pressed = entry
                    try:
                        while not self._stop_event.is_set():
                            chunk = os.read(fd, INPUT_EVENT_SIZE * 16)
                            if not chunk:
                                raise OSError("EOF")
                            for offset in range(0, len(chunk) - (len(chunk) % INPUT_EVENT_SIZE), INPUT_EVENT_SIZE):
                                ev = parse_input_event(chunk[offset : offset + INPUT_EVENT_SIZE])
                                if ev is None or ev[0] != EV_KEY:
                                    continue
                                _, code, value = ev
                                if value == 2:
                                    continue  # ignore autorepeat
                                btn = format_evdev_button(code)
                                if not btn:
                                    continue
                                if value == 1 and btn not in pressed:
                                    pressed.add(btn)
                                    self._on_button(btn, True)
                                elif value == 0 and btn in pressed:
                                    pressed.discard(btn)
                                    self._on_button(btn, False)
                    except BlockingIOError:
                        continue
                    except OSError:
                        _close_fd(fd)
        finally:
            for fd in list(open_fds.keys()):
                _close_fd(fd)
