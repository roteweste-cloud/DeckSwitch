"""Pure-Python `/dev/uinput` virtual keyboard emitter for toggling Chrome F11 fullscreen."""

from __future__ import annotations

import logging
import os
import struct
import threading
import time
from typing import Dict, Optional

# Linux uinput constants (x86_64)
EV_SYN = 0x00
SYN_REPORT = 0x00
EV_KEY = 0x01
KEY_F11 = 87
BUS_USB = 0x03

# ioctl numbers from <linux/uinput.h>
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_DEV_SETUP = 0x405C5503   # _IOW('U', 3, struct uinput_setup [92 bytes])
UI_SET_EVBIT = 0x40045564   # _IOW('U', 100, int)
UI_SET_KEYBIT = 0x40045565  # _IOW('U', 101, int)

UINPUT_SETUP_STRUCT = struct.Struct("<HHHH80sI")   # 92 bytes (0x5c)
INPUT_EVENT_STRUCT = struct.Struct("<qqHHi")       # 24 bytes (x86_64)

DEFAULT_DEVICE_NAME = "DeckSwitch Virtual Keyboard"


def build_uinput_setup(
    name: str = DEFAULT_DEVICE_NAME,
    vendor: int = 0x1234,
    product: int = 0x5678,
    version: int = 1,
) -> bytes:
    """Serialize a Linux `struct uinput_setup` (92 bytes)."""
    encoded = name.encode("utf-8")[:79]
    return UINPUT_SETUP_STRUCT.pack(BUS_USB, vendor, product, version, encoded, 0)


def build_input_event(ev_type: int, code: int, value: int, tv_sec: int = 0, tv_usec: int = 0) -> bytes:
    """Serialize one Linux x86_64 `struct input_event` (24 bytes)."""
    return INPUT_EVENT_STRUCT.pack(tv_sec, tv_usec, ev_type, code, value)


class UInputKeyboard:
    """Manages a lightweight virtual keyboard device that emits KEY_F11."""

    def __init__(
        self,
        device_path: str = "/dev/uinput",
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self._device_path = device_path
        self._logger = logger or logging.getLogger("deckswitch.uinput")
        self._lock = threading.Lock()
        self._fd: Optional[int] = None
        self._last_error: Optional[str] = None

    @property
    def status(self) -> Dict[str, object]:
        return {
            "ready": self._fd is not None,
            "error": self._last_error,
        }

    def open(self) -> bool:
        with self._lock:
            if self._fd is not None:
                return True
            if not os.path.exists(self._device_path):
                self._last_error = f"{self._device_path} nicht verfügbar"
                return False
            try:
                import fcntl  # Linux only

                fd = os.open(self._device_path, os.O_WRONLY | getattr(os, "O_NONBLOCK", 0))
                try:
                    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
                    fcntl.ioctl(fd, UI_SET_KEYBIT, KEY_F11)
                    fcntl.ioctl(fd, UI_DEV_SETUP, build_uinput_setup())
                    fcntl.ioctl(fd, UI_DEV_CREATE)
                except Exception:
                    os.close(fd)
                    raise
                self._fd = fd
                self._last_error = None
                self._logger.info("Virtuelle F11-Tastatur über %s bereit.", self._device_path)
                return True
            except Exception as exc:
                self._last_error = str(exc)
                self._logger.warning("Konnte /dev/uinput nicht initialisieren: %s", exc)
                return False

    def send_f11(self, hold_s: float = 0.035) -> bool:
        """Emit KEY_F11 press + release via the virtual keyboard."""
        if self._fd is None and not self.open():
            return False
        with self._lock:
            if self._fd is None:
                return False
            try:
                os.write(self._fd, build_input_event(EV_KEY, KEY_F11, 1))
                os.write(self._fd, build_input_event(EV_SYN, SYN_REPORT, 0))
                time.sleep(hold_s)
                os.write(self._fd, build_input_event(EV_KEY, KEY_F11, 0))
                os.write(self._fd, build_input_event(EV_SYN, SYN_REPORT, 0))
                return True
            except OSError as exc:
                self._last_error = str(exc)
                self._logger.warning("Fehler beim Senden von F11: %s", exc)
                self._close_unlocked()
                return False

    def _close_unlocked(self) -> None:
        if self._fd is None:
            return
        try:
            import fcntl

            fcntl.ioctl(self._fd, UI_DEV_DESTROY)
        except Exception:
            pass
        try:
            os.close(self._fd)
        except OSError:
            pass
        self._fd = None

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()
