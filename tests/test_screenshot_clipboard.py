import json
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_modules"))

from deckswitch.screenshot_clipboard import (
    PNG_MAGIC,
    ScreenshotClipboardManager,
    build_capture_commands,
    find_gamescope_pipewire_target,
    parse_png_dimensions,
    parse_proc_environ,
)


def _make_minimal_png(width: int = 1280, height: int = 800) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_chunk = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    return PNG_MAGIC + ihdr_chunk


class TestScreenshotClipboard(unittest.TestCase):
    def test_parse_png_dimensions_valid_and_invalid(self) -> None:
        self.assertEqual(parse_png_dimensions(_make_minimal_png(1280, 800)), (1280, 800))
        self.assertEqual(parse_png_dimensions(_make_minimal_png(1920, 1080)), (1920, 1080))
        self.assertIsNone(parse_png_dimensions(b"not a png"))
        self.assertIsNone(parse_png_dimensions(_make_minimal_png(0, 800)))
        self.assertIsNone(parse_png_dimensions(PNG_MAGIC + b"\x00\x00\x00\x0dFAKE" + b"\x00" * 17))

    def test_find_gamescope_pipewire_target(self) -> None:
        pw_dump = json.dumps(
            [
                {
                    "id": 10,
                    "type": "PipeWire:Interface:Node",
                    "info": {
                        "props": {
                            "media.class": "Audio/Sink",
                            "node.name": "alsa_output",
                        }
                    },
                },
                {
                    "id": 42,
                    "type": "PipeWire:Interface:Node",
                    "info": {
                        "props": {
                            "media.class": "Video/Source",
                            "node.name": "gamescope",
                            "media.name": "Gamescope",
                        }
                    },
                },
            ]
        )
        self.assertEqual(find_gamescope_pipewire_target(pw_dump), "gamescope")
        self.assertIsNone(find_gamescope_pipewire_target("not json"))

    def test_find_gamescope_pipewire_target_fallback_video_node(self) -> None:
        pw_dump = json.dumps(
            [
                {
                    "id": 99,
                    "type": "PipeWire:Interface:Node",
                    "info": {
                        "props": {
                            "media.class": "Stream/Output/Video/Source",
                            "node.name": "compositor-video",
                        }
                    },
                }
            ]
        )
        self.assertEqual(find_gamescope_pipewire_target(pw_dump), "compositor-video")

    def test_parse_proc_environ(self) -> None:
        raw = b"DISPLAY=:1\x00XAUTHORITY=/run/user/1000/xauth_abc\x00EMPTY=\x00INVALID\x00"
        parsed = parse_proc_environ(raw)
        self.assertEqual(parsed["DISPLAY"], ":1")
        self.assertEqual(parsed["XAUTHORITY"], "/run/user/1000/xauth_abc")
        self.assertEqual(parsed["EMPTY"], "")
        self.assertNotIn("INVALID", parsed)

    def test_build_capture_commands_order(self) -> None:
        available = {
            "gst-launch-1.0": "/usr/bin/gst-launch-1.0",
            "spectacle": "/usr/bin/spectacle",
            "grim": None,
            "import": None,
            "scrot": None,
        }
        cmds = build_capture_commands("/tmp/out.png", "gamescope", which=lambda name: available.get(name))
        names = [c[0] for c in cmds]
        self.assertEqual(names, ["gstreamer:gamescope", "gstreamer:auto", "spectacle"])
        self.assertIn("target-object=gamescope", cmds[0][1])
        self.assertIn("num-buffers=1", cmds[0][1])
        self.assertIn("location=/tmp/out.png", cmds[0][1])

    def test_capture_to_clipboard_success_updates_status(self) -> None:
        mgr = ScreenshotClipboardManager()
        sample_png = _make_minimal_png(1280, 800)

        with (
            mock.patch.object(mgr, "_capture_png", return_value=(sample_png, "gstreamer:gamescope", None)),
            mock.patch.object(mgr, "_spawn_clipboard_workers", return_value=([":1", ":0"], None)),
        ):
            res = mgr.capture_to_clipboard()

        self.assertTrue(res["ok"])
        self.assertEqual(res["width"], 1280)
        self.assertEqual(res["height"], 800)
        self.assertEqual(res["displays"], [":1", ":0"])
        self.assertEqual(res["method"], "gstreamer:gamescope")

        status = mgr.status
        self.assertTrue(status["last_ok"])
        self.assertEqual(status["last_size"], "1280x800")
        self.assertEqual(status["last_bytes"], len(sample_png))
        self.assertEqual(status["last_displays"], [":1", ":0"])
        self.assertIsNone(status["last_error"])

    def test_capture_to_clipboard_failure_updates_status(self) -> None:
        mgr = ScreenshotClipboardManager()
        with mock.patch.object(mgr, "_capture_png", return_value=(None, None, "gst-launch-1.0: Timeout")):
            res = mgr.capture_to_clipboard()

        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "gst-launch-1.0: Timeout")
        self.assertFalse(mgr.status["last_ok"])
        self.assertEqual(mgr.status["last_error"], "gst-launch-1.0: Timeout")


if __name__ == "__main__":
    unittest.main()
