"""Passive HIDRAW reader for the Steam Deck built-in controller (28de:1205).

Button offsets and bitmasks match upstream Linux kernel `drivers/hid/hid-steam.c`
(`steam_deck_button_mappings`, `ID_CONTROLLER_DECK_STATE = 0x09`).
"""

from __future__ import annotations

import logging
import os
import select
import threading
import time
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple

STEAM_DECK_VID = 0x28DE
STEAM_DECK_PID = 0x1205
REPORT_SIZE = 64
ID_CONTROLLER_DECK_STATE = 0x09

# Mapping verified against linux/drivers/hid/hid-steam.c
STEAM_DECK_BUTTON_MASKS: Tuple[Tuple[str, int, int], ...] = (
    ("DECK:R2", 8, 0),
    ("DECK:L2", 8, 1),
    ("DECK:R1", 8, 2),
    ("DECK:L1", 8, 3),
    ("DECK:Y", 8, 4),
    ("DECK:B", 8, 5),
    ("DECK:X", 8, 6),
    ("DECK:A", 8, 7),
    ("DECK:DPAD_UP", 9, 0),
    ("DECK:DPAD_RIGHT", 9, 1),
    ("DECK:DPAD_LEFT", 9, 2),
    ("DECK:DPAD_DOWN", 9, 3),
    ("DECK:VIEW", 9, 4),
    ("DECK:STEAM", 9, 5),
    ("DECK:MENU", 9, 6),
    ("DECK:L5", 9, 7),
    ("DECK:R5", 10, 0),
    ("DECK:LPAD_CLICK", 10, 1),
    ("DECK:RPAD_CLICK", 10, 2),
    ("DECK:L3", 10, 6),
    ("DECK:R3", 11, 2),
    ("DECK:L4", 13, 1),
    ("DECK:R4", 13, 2),
    ("DECK:QAM", 14, 2),
)

BUTTON_BYTE_INDICES: Tuple[int, ...] = (8, 9, 10, 11, 13, 14)


def parse_deck_report(data: bytes) -> Optional[Tuple[Tuple[int, ...], FrozenSet[str]]]:
    """Parse a 64-byte Steam Deck HID input report.

    Returns `(raw_button_bytes, pressed_button_ids)` or `None` for non-state packets.
    """
    if len(data) != REPORT_SIZE or data[0] != 0x01 or data[1] != 0x00 or data[2] != ID_CONTROLLER_DECK_STATE:
        return None
    raw_bytes = (data[8], data[9], data[10], data[11], data[13], data[14])
    pressed = frozenset(
        name for name, offset, bit in STEAM_DECK_BUTTON_MASKS if (data[offset] & (1 << bit)) != 0
    )
    return raw_bytes, pressed


def _parse_uevent(text: str) -> Dict[str, str]:
    info: Dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            key, val = line.split("=", 1)
            info[key.strip()] = val.strip()
    return info


def is_steam_deck_hid_id(hid_id: str) -> bool:
    """Return True if a sysfs HID_ID line matches Valve Steam Deck (28de:1205)."""
    parts = hid_id.split(":")
    if len(parts) != 3:
        return False
    try:
        vid = int(parts[1], 16)
        pid = int(parts[2], 16)
    except ValueError:
        return False
    return vid == STEAM_DECK_VID and pid == STEAM_DECK_PID


def find_steam_deck_hidraw_candidates(
    sysfs_root: str = "/sys/class/hidraw",
    dev_root: str = "/dev",
) -> List[str]:
    """Return candidate `/dev/hidraw*` paths for the Steam Deck raw controller interface.

    Prefers `input2` (the Valve `client_hdev` node created by `hid-steam`).
    """
    if not os.path.isdir(sysfs_root):
        return []

    preferred: List[str] = []
    fallback: List[str] = []

    try:
        entries = sorted(os.listdir(sysfs_root))
    except OSError:
        return []

    for entry in entries:
        if not entry.startswith("hidraw"):
            continue
        uevent_path = os.path.join(sysfs_root, entry, "device", "uevent")
        try:
            with open(uevent_path, "r", encoding="utf-8", errors="ignore") as fh:
                meta = _parse_uevent(fh.read())
        except OSError:
            continue

        if not is_steam_deck_hid_id(meta.get("HID_ID", "")):
            continue

        dev_path = f"{dev_root.rstrip('/')}/{entry}"
        hid_phys = meta.get("HID_PHYS", "").lower()
        if "input2" in hid_phys:
            preferred.append(dev_path)
        else:
            fallback.append(dev_path)

    return preferred or fallback


def is_steam_running(proc_root: str = "/proc") -> bool:
    """Check whether the Steam client process is running.

    Opening the virtual `client_hdev` hidraw increments `steam->client_opened` in
    `hid-steam`, which disables kernel lizard mode if Steam is not running. Guarding
    on Steam's presence guarantees we never interfere outside Steam sessions.
    """
    if not os.path.isdir(proc_root):
        return False
    try:
        for entry in os.listdir(proc_root):
            if not entry.isdigit():
                continue
            comm_path = os.path.join(proc_root, entry, "comm")
            try:
                with open(comm_path, "r", encoding="utf-8", errors="ignore") as fh:
                    if fh.read().strip() == "steam":
                        return True
            except OSError:
                continue
    except OSError:
        return False
    return False


class SteamDeckHidReader:
    """Background thread reading passive 64-byte reports from the Steam Deck controller."""

    def __init__(
        self,
        on_button: Callable[[str, bool], None],
        logger: Optional[logging.Logger] = None,
        require_steam_running: bool = True,
    ) -> None:
        self._on_button = on_button
        self._logger = logger or logging.getLogger("deckswitch.hid")
        self._require_steam_running = require_steam_running
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._connected = False
        self._device_path: Optional[str] = None
        self._last_error: Optional[str] = None

    @property
    def status(self) -> Dict[str, object]:
        return {
            "connected": self._connected,
            "device": self._device_path,
            "error": self._last_error,
        }

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="deckswitch-hid", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._connected = False
        self._device_path = None

    def _emit_diff(self, prev: FrozenSet[str], curr: FrozenSet[str]) -> None:
        for btn in curr - prev:
            self._on_button(btn, True)
        for btn in prev - curr:
            self._on_button(btn, False)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            if self._require_steam_running and not is_steam_running():
                self._connected = False
                self._device_path = None
                self._last_error = "Warte auf Steam-Client"
                self._stop_event.wait(2.0)
                continue

            candidates = find_steam_deck_hidraw_candidates()
            if not candidates:
                self._connected = False
                self._device_path = None
                self._last_error = "Kein Steam-Deck-HIDRAW gefunden"
                self._stop_event.wait(2.0)
                continue

            path = candidates[0]
            fd: Optional[int] = None
            prev_raw: Optional[Tuple[int, ...]] = None
            prev_buttons: FrozenSet[str] = frozenset()
            last_steam_check = time.monotonic()

            try:
                flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                fd = os.open(path, flags)
                self._connected = True
                self._device_path = path
                self._last_error = None
                self._logger.info("Verbunden mit Steam Deck Controller: %s", path)

                while not self._stop_event.is_set():
                    now = time.monotonic()
                    if self._require_steam_running and (now - last_steam_check) >= 5.0:
                        last_steam_check = now
                        if not is_steam_running():
                            self._logger.info("Steam wurde beendet; schließe HIDRAW vorübergehend.")
                            break

                    readable, _, _ = select.select([fd], [], [], 0.25)
                    if not readable:
                        continue

                    while not self._stop_event.is_set():
                        try:
                            packet = os.read(fd, REPORT_SIZE)
                        except BlockingIOError:
                            break
                        if not packet:
                            raise OSError("EOF auf HIDRAW-Gerät")

                        parsed = parse_deck_report(packet)
                        if parsed is None:
                            continue
                        raw_bytes, pressed = parsed
                        if prev_raw is None:
                            # First packet sets baseline to prevent false presses on attach
                            prev_raw = raw_bytes
                            prev_buttons = pressed
                            continue
                        if raw_bytes == prev_raw:
                            continue
                        prev_raw = raw_bytes
                        self._emit_diff(prev_buttons, pressed)
                        prev_buttons = pressed
            except OSError as exc:
                self._last_error = str(exc)
                self._logger.warning("HIDRAW-Verbindung unterbrochen (%s): %s", path, exc)
            finally:
                if prev_buttons:
                    self._emit_diff(prev_buttons, frozenset())
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                self._connected = False
                self._device_path = None

            if not self._stop_event.is_set():
                self._stop_event.wait(1.5)
