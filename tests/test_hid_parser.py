import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))

from deckswitch.hid_reader import (
    ID_CONTROLLER_DECK_STATE,
    REPORT_SIZE,
    STEAM_DECK_BUTTON_MASKS,
    find_steam_deck_hidraw_candidates,
    is_steam_deck_hid_id,
    parse_deck_report,
)
import tempfile


def _make_report(*button_names: str, msg_type: int = ID_CONTROLLER_DECK_STATE) -> bytes:
    buf = bytearray(REPORT_SIZE)
    buf[0] = 0x01
    buf[1] = 0x00
    buf[2] = msg_type
    buf[3] = 56
    lookup = {name: (offset, bit) for name, offset, bit in STEAM_DECK_BUTTON_MASKS}
    for name in button_names:
        offset, bit = lookup[name]
        buf[offset] |= 1 << bit
    return bytes(buf)


class TestHidParser(unittest.TestCase):
    def test_empty_report(self) -> None:
        parsed = parse_deck_report(_make_report())
        self.assertIsNotNone(parsed)
        raw, pressed = parsed
        self.assertEqual(raw, (0, 0, 0, 0, 0, 0))
        self.assertEqual(pressed, frozenset())

    def test_back_paddles_exact_masks(self) -> None:
        for paddle in ("DECK:L4", "DECK:R4", "DECK:L5", "DECK:R5"):
            parsed = parse_deck_report(_make_report(paddle))
            self.assertIsNotNone(parsed)
            _, pressed = parsed
            self.assertEqual(pressed, frozenset({paddle}))

    def test_combo_and_face_buttons(self) -> None:
        expected = {"DECK:L4", "DECK:R4", "DECK:A", "DECK:STEAM", "DECK:QAM", "DECK:DPAD_UP"}
        parsed = parse_deck_report(_make_report(*expected))
        self.assertIsNotNone(parsed)
        _, pressed = parsed
        self.assertEqual(pressed, frozenset(expected))

    def test_rejects_invalid_packets(self) -> None:
        self.assertIsNone(parse_deck_report(b"\x01\x00\x09"))
        self.assertIsNone(parse_deck_report(_make_report(msg_type=0x04)))  # battery event
        bad_header = bytearray(_make_report("DECK:R5"))
        bad_header[0] = 0x02
        self.assertIsNone(parse_deck_report(bytes(bad_header)))

    def test_hid_id_matching(self) -> None:
        self.assertTrue(is_steam_deck_hid_id("0003:000028DE:00001205"))
        self.assertTrue(is_steam_deck_hid_id("0003:000028de:00001205"))
        self.assertFalse(is_steam_deck_hid_id("0003:000028DE:00001102"))
        self.assertFalse(is_steam_deck_hid_id("0003:0000045E:0000028E"))
        self.assertFalse(is_steam_deck_hid_id("invalid"))

    def test_prefers_input2_hidraw_node(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sysfs = os.path.join(tmp, "hidraw")
            for name, phys in (
                ("hidraw0", "usb-0000:04:00.4-3/input0"),
                ("hidraw1", "usb-0000:04:00.4-3/input1"),
                ("hidraw2", "usb-0000:04:00.4-3/input2"),
            ):
                dev_dir = os.path.join(sysfs, name, "device")
                os.makedirs(dev_dir)
                with open(os.path.join(dev_dir, "uevent"), "w", encoding="utf-8") as fh:
                    fh.write(f"HID_ID=0003:000028DE:00001205\nHID_PHYS={phys}\n")

            candidates = find_steam_deck_hidraw_candidates(sysfs_root=sysfs, dev_root="/dev")
            self.assertEqual(candidates, ["/dev/hidraw2"])


if __name__ == "__main__":
    unittest.main()
