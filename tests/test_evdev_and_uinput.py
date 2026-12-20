import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))

from deckswitch.evdev_reader import (
    DeviceMeta,
    EV_KEY,
    INPUT_EVENT_SIZE,
    INPUT_EVENT_STRUCT,
    VIRTUAL_KEYBOARD_NAME,
    format_evdev_button,
    parse_capability_mask,
    parse_input_event,
    should_monitor_device,
)
from deckswitch.uinput_keys import (
    KEY_F11,
    UI_DEV_SETUP,
    UI_SET_EVBIT,
    UI_SET_KEYBIT,
    UINPUT_SETUP_STRUCT,
    build_input_event,
    build_uinput_setup,
)


class TestEvdevAndUinput(unittest.TestCase):
    def test_input_event_roundtrip(self) -> None:
        raw = INPUT_EVENT_STRUCT.pack(123456, 789, EV_KEY, 183, 1)
        self.assertEqual(len(raw), INPUT_EVENT_SIZE)
        self.assertEqual(INPUT_EVENT_SIZE, 24)
        self.assertEqual(parse_input_event(raw), (EV_KEY, 183, 1))
        self.assertIsNone(parse_input_event(raw[:10]))

    def test_capability_mask_parsing(self) -> None:
        mask = parse_capability_mask("1 0000000000000000")
        self.assertEqual(mask, 1 << 64)
        self.assertEqual(parse_capability_mask("2"), 1 << EV_KEY)

    def test_format_evdev_button(self) -> None:
        self.assertEqual(format_evdev_button(183), "KEY:F13")
        self.assertEqual(format_evdev_button(87), "KEY:F11")
        self.assertEqual(format_evdev_button(0x137), "EXT:BTN_TR")
        self.assertIsNone(format_evdev_button(0x110))  # BTN_LEFT mouse click ignored
        self.assertIsNone(format_evdev_button(116))    # KEY_POWER ignored

    def test_device_filtering(self) -> None:
        own_kb = DeviceMeta("/dev/input/event1", VIRTUAL_KEYBOARD_NAME, "1234", "5678", "", True, True, False)
        deck_raw = DeviceMeta("/dev/input/event2", "Valve Steam Deck", "28de", "1205", "usb/input2", True, False, True)
        steam_xinput = DeviceMeta("/dev/input/event3", "Steam Virtual Gamepad", "28de", "11ff", "", True, False, True)
        ext_xbox = DeviceMeta("/dev/input/event4", "Xbox Wireless Controller", "045e", "0b13", "bt", True, False, True)
        ext_kb = DeviceMeta("/dev/input/event5", "USB Keyboard", "046d", "c31c", "usb", True, True, False)
        steam_vkb = DeviceMeta("/dev/input/event6", "Steam Input", "0000", "0000", "", True, True, False)
        mouse_only = DeviceMeta("/dev/input/event7", "Logitech Mouse", "046d", "c077", "usb", True, False, False)

        self.assertFalse(should_monitor_device(own_kb))
        self.assertFalse(should_monitor_device(deck_raw))
        self.assertFalse(should_monitor_device(steam_xinput))
        self.assertFalse(should_monitor_device(mouse_only))
        self.assertTrue(should_monitor_device(ext_xbox))
        self.assertTrue(should_monitor_device(ext_kb))
        self.assertTrue(should_monitor_device(steam_vkb))

    def test_uinput_setup_struct_and_ioctls(self) -> None:
        self.assertEqual(UINPUT_SETUP_STRUCT.size, 92)
        setup = build_uinput_setup()
        self.assertEqual(len(setup), 92)
        self.assertTrue(setup[8:].startswith(VIRTUAL_KEYBOARD_NAME.encode("utf-8")))
        self.assertEqual(UI_DEV_SETUP, 0x405C5503)
        self.assertEqual(UI_SET_EVBIT, 0x40045564)
        self.assertEqual(UI_SET_KEYBIT, 0x40045565)
        self.assertEqual(KEY_F11, 87)

        ev = build_input_event(EV_KEY, KEY_F11, 1)
        self.assertEqual(len(ev), 24)
        self.assertEqual(parse_input_event(ev), (EV_KEY, KEY_F11, 1))


if __name__ == "__main__":
    unittest.main()
