"""Zero-dependency game screenshot capture and X11/Wayland clipboard manager for SteamOS.

Designed for SteamOS Gaming Mode (Gamescope + PipeWire + XWayland) as well as Desktop Mode:
- Captures a single PNG frame from Gamescope via GStreamer (`pipewiresrc`), with fallbacks
  to `spectacle`, `grim`, `import`, and `scrot`.
- Serves the PNG image as `image/png` on the X11 `CLIPBOARD` selection using `libX11.so.6`
  via `ctypes` (no `xclip` required on stock immutable SteamOS), supporting both direct
  transfers and ICCCM `INCR` chunked transfers for large screenshots.
- Runs capture and clipboard helpers under the desktop user (`deck`) so PipeWire and
  XWayland peer-credential auth succeed even though Decky's plugin backend runs as `root`.
"""

from __future__ import annotations

import ctypes
import glob
import json
import logging
import os
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# X11 constants (x86_64 Linux)
X_PROPERTY_NOTIFY = 28
X_SELECTION_CLEAR = 29
X_SELECTION_REQUEST = 30
X_SELECTION_NOTIFY = 31
X_PROPERTY_DELETE = 1
X_PROP_MODE_REPLACE = 0
X_XA_ATOM = 4
X_XA_INTEGER = 19
X_CURRENT_TIME = 0
X_PROPERTY_CHANGE_MASK = 1 << 22


def parse_png_dimensions(data: bytes) -> Optional[Tuple[int, int]]:
    """Validate PNG signature + IHDR chunk and return `(width, height)`."""
    if len(data) < 24 or not data.startswith(PNG_MAGIC):
        return None
    if data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    if width == 0 or height == 0:
        return None
    return width, height


def find_gamescope_pipewire_target(pw_dump_output: str) -> Optional[str]:
    """Parse `pw-dump` JSON and return the preferred Gamescope video source node name."""
    try:
        items = json.loads(pw_dump_output)
    except (ValueError, TypeError):
        return None
    if not isinstance(items, list):
        return None

    fallback_video: Optional[str] = None
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "PipeWire:Interface:Node":
            continue
        info = item.get("info")
        if not isinstance(info, dict):
            continue
        props = info.get("props")
        if not isinstance(props, dict):
            continue
        media_class = str(props.get("media.class", "")).lower()
        if "video/source" not in media_class:
            continue

        node_name = str(props.get("node.name", "")).strip()
        media_name = str(props.get("media.name", "")).strip()
        app_name = str(props.get("application.name", "")).strip()
        haystack = f"{node_name} {media_name} {app_name}".lower()

        if "gamescope" in haystack:
            return node_name or str(item.get("id", "")) or "gamescope"
        if fallback_video is None and node_name:
            fallback_video = node_name

    return fallback_video


def parse_proc_environ(raw: bytes) -> Dict[str, str]:
    """Parse NUL-delimited `/proc/<pid>/environ` bytes into a dict."""
    env: Dict[str, str] = {}
    for entry in raw.split(b"\x00"):
        if not entry or b"=" not in entry:
            continue
        key_b, val_b = entry.split(b"=", 1)
        try:
            key = key_b.decode("utf-8", errors="ignore")
            val = val_b.decode("utf-8", errors="ignore")
        except Exception:
            continue
        if key:
            env[key] = val
    return env


def resolve_user_identity(preferred_user: Optional[str] = None) -> Dict[str, Any]:
    """Resolve target desktop user (uid, gid, username, home, runtime_dir)."""
    username = preferred_user or os.environ.get("DECKY_USER") or "deck"
    uid = 1000
    gid = 1000
    home = os.environ.get("DECKY_USER_HOME") or f"/home/{username}"

    try:
        import pwd  # Linux only

        pw = None
        for candidate in (username, "deck"):
            try:
                pw = pwd.getpwnam(candidate)
                break
            except KeyError:
                continue
        if pw is None:
            pw = pwd.getpwuid(os.getuid())
        username = pw.pw_name
        uid = pw.pw_uid
        gid = pw.pw_gid
        home = pw.pw_dir
    except Exception:
        pass

    runtime_dir = f"/run/user/{uid}"
    return {
        "username": username,
        "uid": uid,
        "gid": gid,
        "home": home,
        "runtime_dir": runtime_dir,
    }


def _scan_proc_for_display_env(keywords: Sequence[str]) -> List[Dict[str, str]]:
    """Inspect `/proc/<pid>/environ` for processes matching any keyword."""
    results: List[Dict[str, str]] = []
    if not os.path.isdir("/proc"):
        return results
    lowered = tuple(k.lower() for k in keywords)
    try:
        entries = os.listdir("/proc")
    except OSError:
        return results

    for name in entries:
        if not name.isdigit():
            continue
        comm_path = f"/proc/{name}/comm"
        cmdline_path = f"/proc/{name}/cmdline"
        env_path = f"/proc/{name}/environ"
        try:
            with open(comm_path, "rb") as fh:
                comm = fh.read().decode("utf-8", errors="ignore").strip().lower()
            matched = any(k in comm for k in lowered)
            if not matched:
                with open(cmdline_path, "rb") as fh:
                    cmdline = fh.read().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
                matched = any(k in cmdline for k in lowered)
            if not matched:
                continue
            with open(env_path, "rb") as fh:
                env = parse_proc_environ(fh.read())
            if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
                results.append(env)
        except OSError:
            continue
    return results


def discover_x11_targets(runtime_dir: str) -> List[Tuple[str, Optional[str]]]:
    """Return ordered `(DISPLAY, XAUTHORITY)` pairs prioritizing Chrome and Gamescope `:1`."""
    discovered: Dict[str, Optional[str]] = {}
    order: List[str] = []

    def add_target(display: str, xauth: Optional[str]) -> None:
        disp = display.strip()
        if not disp:
            return
        if disp not in discovered:
            order.append(disp)
            discovered[disp] = xauth
        elif not discovered[disp] and xauth:
            discovered[disp] = xauth

    # 1. Exact environment of running Chrome / Chromium processes (highest priority)
    for env in _scan_proc_for_display_env(("chrome", "chromium")):
        if env.get("DISPLAY"):
            add_target(env["DISPLAY"], env.get("XAUTHORITY"))

    # 2. Environment of Gamescope / Steam / Xwayland
    default_xauth: Optional[str] = None
    for env in _scan_proc_for_display_env(("gamescope", "steam", "xwayland")):
        if env.get("XAUTHORITY") and not default_xauth:
            default_xauth = env["XAUTHORITY"]
        if env.get("DISPLAY"):
            add_target(env["DISPLAY"], env.get("XAUTHORITY"))

    # 3. Check runtime dir for KDE/XWayland xauth files
    if not default_xauth and os.path.isdir(runtime_dir):
        for candidate in sorted(glob.glob(os.path.join(runtime_dir, "xauth_*"))):
            if os.path.isfile(candidate):
                default_xauth = candidate
                break

    # 4. Scan active X11 unix sockets; prioritize :1 (Gamescope apps/Chrome) then :0
    socket_displays: List[str] = []
    if os.path.isdir("/tmp/.X11-unix"):
        for sock in sorted(glob.glob("/tmp/.X11-unix/X*")):
            base = os.path.basename(sock)
            if base.startswith("X") and base[1:].isdigit():
                socket_displays.append(f":{base[1:]}")

    if ":1" in socket_displays:
        add_target(":1", default_xauth)
    if ":0" in socket_displays:
        add_target(":0", default_xauth)
    for disp in socket_displays:
        add_target(disp, default_xauth)

    # 5. Fallback to current env DISPLAY if nothing else found
    if not order and os.environ.get("DISPLAY"):
        add_target(os.environ["DISPLAY"], os.environ.get("XAUTHORITY") or default_xauth)

    return [(disp, discovered[disp]) for disp in order]


def discover_wayland_display(runtime_dir: str) -> Optional[str]:
    """Return an active Wayland socket name (e.g. `wayland-0`) if available."""
    for env in _scan_proc_for_display_env(("chrome", "chromium", "gamescope", "plasmashell")):
        wd = env.get("WAYLAND_DISPLAY", "").strip()
        if wd:
            return wd
    if os.path.isdir(runtime_dir):
        for sock in sorted(glob.glob(os.path.join(runtime_dir, "wayland-*"))):
            if not sock.endswith(".lock"):
                return os.path.basename(sock)
    return os.environ.get("WAYLAND_DISPLAY") or None


def _build_user_env(
    user_info: Dict[str, Any],
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    env = os.environ.copy()
    env["HOME"] = user_info["home"]
    env["USER"] = user_info["username"]
    env["LOGNAME"] = user_info["username"]
    env["XDG_RUNTIME_DIR"] = user_info["runtime_dir"]
    bus_path = os.path.join(user_info["runtime_dir"], "bus")
    if os.path.exists(bus_path):
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_path}"
    if extra:
        for k, v in extra.items():
            if v is not None:
                env[k] = v
    return env


def _make_drop_privs_fn(user_info: Dict[str, Any]) -> Optional[Callable[[], None]]:
    """Return a `preexec_fn` that drops root privileges to the Steam Deck user on POSIX."""
    if os.name != "posix":
        return None
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    uid = int(user_info["uid"])
    gid = int(user_info["gid"])
    if uid == 0:
        return None

    def _drop() -> None:
        os.setgid(gid)
        try:
            os.initgroups(user_info["username"], gid)
        except Exception:
            pass
        os.setuid(uid)

    return _drop


def build_capture_commands(
    output_path: str,
    pw_target: Optional[str],
    which: Callable[[str], Optional[str]] = shutil.which,
) -> List[Tuple[str, List[str]]]:
    """Build ordered list of `(method_name, argv)` commands to capture a PNG screenshot."""
    commands: List[Tuple[str, List[str]]] = []

    gst = which("gst-launch-1.0")
    if gst:
        target = pw_target or "gamescope"
        commands.append(
            (
                f"gstreamer:{target}",
                [
                    gst,
                    "-q",
                    "pipewiresrc",
                    f"target-object={target}",
                    "num-buffers=1",
                    "!",
                    "videoconvert",
                    "!",
                    "video/x-raw,format=RGB",
                    "!",
                    "pngenc",
                    "compression-level=3",
                    "!",
                    "filesink",
                    f"location={output_path}",
                ],
            )
        )
        commands.append(
            (
                "gstreamer:auto",
                [
                    gst,
                    "-q",
                    "pipewiresrc",
                    "num-buffers=1",
                    "!",
                    "videoconvert",
                    "!",
                    "pngenc",
                    "compression-level=3",
                    "!",
                    "filesink",
                    f"location={output_path}",
                ],
            )
        )

    spectacle = which("spectacle")
    if spectacle:
        commands.append(("spectacle", [spectacle, "-b", "-n", "-o", output_path]))

    grim = which("grim")
    if grim:
        commands.append(("grim", [grim, output_path]))

    im_import = which("import")
    if im_import:
        commands.append(("imagemagick", [im_import, "-window", "root", output_path]))

    scrot = which("scrot")
    if scrot:
        commands.append(("scrot", [scrot, "-o", output_path]))

    return commands


# ---------------------------------------------------------------------------
# Pure-Python X11 CLIPBOARD selection owner (ctypes + libX11.so.6)
# ---------------------------------------------------------------------------

class _XSelectionRequestEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("owner", ctypes.c_ulong),
        ("requestor", ctypes.c_ulong),
        ("selection", ctypes.c_ulong),
        ("target", ctypes.c_ulong),
        ("property", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
    ]


class _XSelectionEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("requestor", ctypes.c_ulong),
        ("selection", ctypes.c_ulong),
        ("target", ctypes.c_ulong),
        ("property", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
    ]


class _XPropertyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("atom", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("state", ctypes.c_int),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xselectionrequest", _XSelectionRequestEvent),
        ("xselection", _XSelectionEvent),
        ("xproperty", _XPropertyEvent),
        ("pad", ctypes.c_long * 24),
    ]


_XErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def serve_x11_png_clipboard(png_bytes: bytes, display_name: str) -> int:
    """Own X11 `CLIPBOARD` on `display_name` and serve `image/png` until replaced or terminated."""
    libx11 = ctypes.CDLL("libX11.so.6")

    libx11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    libx11.XOpenDisplay.restype = ctypes.c_void_p
    libx11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    libx11.XCloseDisplay.restype = ctypes.c_int
    libx11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    libx11.XDefaultRootWindow.restype = ctypes.c_ulong
    libx11.XCreateSimpleWindow.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_ulong,
        ctypes.c_ulong,
    ]
    libx11.XCreateSimpleWindow.restype = ctypes.c_ulong
    libx11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    libx11.XInternAtom.restype = ctypes.c_ulong
    libx11.XSetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libx11.XSetSelectionOwner.restype = ctypes.c_int
    libx11.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    libx11.XGetSelectionOwner.restype = ctypes.c_ulong
    libx11.XChangeProperty.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    libx11.XChangeProperty.restype = ctypes.c_int
    libx11.XSendEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_long,
        ctypes.c_void_p,
    ]
    libx11.XSendEvent.restype = ctypes.c_int
    libx11.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
    libx11.XSelectInput.restype = ctypes.c_int
    libx11.XFlush.argtypes = [ctypes.c_void_p]
    libx11.XFlush.restype = ctypes.c_int
    libx11.XPending.argtypes = [ctypes.c_void_p]
    libx11.XPending.restype = ctypes.c_int
    libx11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    libx11.XNextEvent.restype = ctypes.c_int
    libx11.XConnectionNumber.argtypes = [ctypes.c_void_p]
    libx11.XConnectionNumber.restype = ctypes.c_int
    libx11.XMaxRequestSize.argtypes = [ctypes.c_void_p]
    libx11.XMaxRequestSize.restype = ctypes.c_long
    libx11.XExtendedMaxRequestSize.argtypes = [ctypes.c_void_p]
    libx11.XExtendedMaxRequestSize.restype = ctypes.c_long
    libx11.XSetErrorHandler.argtypes = [_XErrorHandler]
    libx11.XSetErrorHandler.restype = ctypes.c_void_p

    # Ignore non-fatal BadWindow errors if a requestor closes mid-transfer
    error_cb = _XErrorHandler(lambda _dpy, _err: 0)
    libx11.XSetErrorHandler(error_cb)

    dpy = libx11.XOpenDisplay(display_name.encode("utf-8"))
    if not dpy:
        return 2

    stop_requested = False

    def _on_signal(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        root = libx11.XDefaultRootWindow(dpy)
        win = libx11.XCreateSimpleWindow(dpy, root, 0, 0, 1, 1, 0, 0, 0)

        atom_clipboard = libx11.XInternAtom(dpy, b"CLIPBOARD", 0)
        atom_targets = libx11.XInternAtom(dpy, b"TARGETS", 0)
        atom_timestamp = libx11.XInternAtom(dpy, b"TIMESTAMP", 0)
        atom_incr = libx11.XInternAtom(dpy, b"INCR", 0)
        atom_png = libx11.XInternAtom(dpy, b"image/png", 0)

        libx11.XSetSelectionOwner(dpy, atom_clipboard, win, X_CURRENT_TIME)
        libx11.XFlush(dpy)
        if libx11.XGetSelectionOwner(dpy, atom_clipboard) != win:
            return 3

        max_req_units = libx11.XExtendedMaxRequestSize(dpy)
        if not max_req_units:
            max_req_units = libx11.XMaxRequestSize(dpy)
        max_direct_bytes = max(65536, min(int(max_req_units) * 4 - 4096, 8 * 1024 * 1024))
        incr_chunk_size = min(262144, max_direct_bytes)

        # Signal readiness to parent process
        try:
            sys.stdout.write("READY\n")
            sys.stdout.flush()
        except Exception:
            pass

        png_buf = ctypes.create_string_buffer(png_bytes, len(png_bytes))
        png_len = len(png_bytes)
        owned_timestamp = int(time.time()) & 0xFFFFFFFF
        incr_transfers: Dict[Tuple[int, int], int] = {}

        xfd = libx11.XConnectionNumber(dpy)
        ev = _XEvent()

        def send_notify(req: _XSelectionRequestEvent, prop: int) -> None:
            reply = _XEvent()
            reply.xselection.type = X_SELECTION_NOTIFY
            reply.xselection.display = req.display
            reply.xselection.requestor = req.requestor
            reply.xselection.selection = req.selection
            reply.xselection.target = req.target
            reply.xselection.property = prop
            reply.xselection.time = req.time
            libx11.XSendEvent(dpy, req.requestor, 0, 0, ctypes.byref(reply))
            libx11.XFlush(dpy)

        while not stop_requested:
            while libx11.XPending(dpy) > 0:
                libx11.XNextEvent(dpy, ctypes.byref(ev))
                ev_type = ev.type

                if ev_type == X_SELECTION_CLEAR:
                    return 0

                if ev_type == X_SELECTION_REQUEST:
                    req = ev.xselectionrequest
                    prop = req.property if req.property != 0 else req.target

                    if req.target == atom_targets:
                        targets_arr = (ctypes.c_ulong * 3)(atom_targets, atom_timestamp, atom_png)
                        libx11.XChangeProperty(
                            dpy,
                            req.requestor,
                            prop,
                            X_XA_ATOM,
                            32,
                            X_PROP_MODE_REPLACE,
                            ctypes.byref(targets_arr),
                            3,
                        )
                        send_notify(req, prop)
                    elif req.target == atom_timestamp:
                        ts_val = ctypes.c_ulong(owned_timestamp)
                        libx11.XChangeProperty(
                            dpy,
                            req.requestor,
                            prop,
                            X_XA_INTEGER,
                            32,
                            X_PROP_MODE_REPLACE,
                            ctypes.byref(ts_val),
                            1,
                        )
                        send_notify(req, prop)
                    elif req.target == atom_png:
                        if png_len <= max_direct_bytes:
                            libx11.XChangeProperty(
                                dpy,
                                req.requestor,
                                prop,
                                atom_png,
                                8,
                                X_PROP_MODE_REPLACE,
                                ctypes.byref(png_buf),
                                png_len,
                            )
                            send_notify(req, prop)
                        else:
                            libx11.XSelectInput(dpy, req.requestor, X_PROPERTY_CHANGE_MASK)
                            size_val = ctypes.c_ulong(png_len)
                            libx11.XChangeProperty(
                                dpy,
                                req.requestor,
                                prop,
                                atom_incr,
                                32,
                                X_PROP_MODE_REPLACE,
                                ctypes.byref(size_val),
                                1,
                            )
                            incr_transfers[(req.requestor, prop)] = 0
                            send_notify(req, prop)
                    else:
                        send_notify(req, 0)

                elif ev_type == X_PROPERTY_NOTIFY:
                    pev = ev.xproperty
                    key = (pev.window, pev.atom)
                    if pev.state == X_PROPERTY_DELETE and key in incr_transfers:
                        offset = incr_transfers[key]
                        if offset >= png_len:
                            libx11.XChangeProperty(
                                dpy,
                                pev.window,
                                pev.atom,
                                atom_png,
                                8,
                                X_PROP_MODE_REPLACE,
                                None,
                                0,
                            )
                            del incr_transfers[key]
                        else:
                            chunk = png_bytes[offset : offset + incr_chunk_size]
                            cbuf = ctypes.create_string_buffer(chunk, len(chunk))
                            libx11.XChangeProperty(
                                dpy,
                                pev.window,
                                pev.atom,
                                atom_png,
                                8,
                                X_PROP_MODE_REPLACE,
                                ctypes.byref(cbuf),
                                len(chunk),
                            )
                            incr_transfers[key] = offset + len(chunk)
                        libx11.XFlush(dpy)

            try:
                select.select([xfd], [], [], 0.25)
            except (InterruptedError, OSError):
                continue

        return 0
    finally:
        libx11.XCloseDisplay(dpy)


# ---------------------------------------------------------------------------
# High-level Screenshot + Clipboard Manager used by main.py
# ---------------------------------------------------------------------------

class ScreenshotClipboardManager:
    """Captures a game screenshot and serves it into the X11/Wayland clipboard."""

    def __init__(
        self,
        preferred_user: Optional[str] = None,
        logger: Optional[logging.Logger] = None,
        capture_timeout_s: float = 3.0,
    ) -> None:
        self._preferred_user = preferred_user
        self._logger = logger or logging.getLogger("deckswitch.screenshot")
        self._capture_timeout_s = capture_timeout_s
        self._lock = threading.Lock()
        self._workers: List[subprocess.Popen[Any]] = []
        self._last_png_path: Optional[str] = None
        self._status: Dict[str, Any] = {
            "ready": True,
            "last_ok": None,
            "last_method": None,
            "last_size": None,
            "last_bytes": 0,
            "last_displays": [],
            "last_error": None,
            "timestamp": 0.0,
        }

    @property
    def status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._status)

    def _detect_pipewire_target(self, user_info: Dict[str, Any]) -> Optional[str]:
        pw_dump = shutil.which("pw-dump")
        if not pw_dump:
            return None
        try:
            proc = subprocess.run(
                [pw_dump],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=_build_user_env(user_info),
                preexec_fn=_make_drop_privs_fn(user_info),
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return find_gamescope_pipewire_target(proc.stdout.decode("utf-8", errors="ignore"))
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def _capture_png(self, user_info: Dict[str, Any], x11_targets: List[Tuple[str, Optional[str]]]) -> Tuple[Optional[bytes], Optional[str], Optional[str]]:
        """Capture a single PNG screenshot. Returns `(png_bytes, method, error)`."""
        pw_target = self._detect_pipewire_target(user_info)
        tmp_fd, tmp_path = tempfile.mkstemp(prefix="deckswitch_shot_", suffix=".png")
        os.close(tmp_fd)
        try:
            # Make temp file writable by the non-root desktop user
            if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
                try:
                    os.chown(tmp_path, int(user_info["uid"]), int(user_info["gid"]))
                except OSError:
                    os.chmod(tmp_path, 0o666)

            extra_env: Dict[str, str] = {}
            if x11_targets:
                extra_env["DISPLAY"] = x11_targets[0][0]
                if x11_targets[0][1]:
                    extra_env["XAUTHORITY"] = x11_targets[0][1]
            wayland = discover_wayland_display(user_info["runtime_dir"])
            if wayland:
                extra_env["WAYLAND_DISPLAY"] = wayland

            env = _build_user_env(user_info, extra_env)
            drop_privs = _make_drop_privs_fn(user_info)
            commands = build_capture_commands(tmp_path, pw_target)
            if not commands:
                return None, None, "Kein Screenshot-Tool (gst-launch-1.0 / spectacle / grim) gefunden"

            last_err = "Screenshot fehlgeschlagen"
            for method, argv in commands:
                try:
                    if os.path.exists(tmp_path):
                        with open(tmp_path, "wb"):
                            pass
                    proc = subprocess.run(
                        argv,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        env=env,
                        preexec_fn=drop_privs,
                        timeout=self._capture_timeout_s,
                        check=False,
                    )
                    if proc.returncode == 0 and os.path.exists(tmp_path):
                        with open(tmp_path, "rb") as fh:
                            data = fh.read()
                        if parse_png_dimensions(data) is not None:
                            return data, method, None
                    stderr_txt = (proc.stderr or b"").decode("utf-8", errors="ignore").strip()
                    last_err = f"{method}: rc={proc.returncode}" + (f" ({stderr_txt[:120]})" if stderr_txt else "")
                except subprocess.TimeoutExpired:
                    last_err = f"{method}: Timeout"
                except OSError as exc:
                    last_err = f"{method}: {exc}"

            return None, None, last_err
        finally:
            try:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass

    def _stop_workers_unlocked(self) -> None:
        for proc in self._workers:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            except OSError:
                pass
        self._workers.clear()
        if self._last_png_path:
            try:
                if os.path.exists(self._last_png_path):
                    os.unlink(self._last_png_path)
            except OSError:
                pass
            self._last_png_path = None

    def _spawn_clipboard_workers(
        self,
        png_bytes: bytes,
        user_info: Dict[str, Any],
        x11_targets: List[Tuple[str, Optional[str]]],
    ) -> Tuple[List[str], Optional[str]]:
        """Spawn persistent clipboard owner process(es) serving `png_bytes`."""
        tmp_fd, png_path = tempfile.mkstemp(prefix="deckswitch_clip_", suffix=".png")
        try:
            with os.fdopen(tmp_fd, "wb") as fh:
                fh.write(png_bytes)
            if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
                try:
                    os.chown(png_path, int(user_info["uid"]), int(user_info["gid"]))
                except OSError:
                    os.chmod(png_path, 0o644)
        except Exception as exc:
            try:
                os.unlink(png_path)
            except OSError:
                pass
            return [], f"Temporäre Datei fehlgeschlagen: {exc}"

        py_modules_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        drop_privs = _make_drop_privs_fn(user_info)
        new_workers: List[subprocess.Popen[Any]] = []
        active_displays: List[str] = []

        # 1. X11 clipboard owner(s) via our built-in libX11 ctypes worker
        for display, xauth in x11_targets:
            extra_env = {
                "DISPLAY": display,
                "PYTHONPATH": py_modules_dir,
            }
            if xauth:
                extra_env["XAUTHORITY"] = xauth
            env = _build_user_env(user_info, extra_env)
            try:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "deckswitch.screenshot_clipboard", "--serve-x11", png_path, display],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    preexec_fn=drop_privs,
                )
                # Wait briefly for READY confirmation so clipboard is active before focus switches
                ready = False
                if proc.stdout is not None:
                    rlist, _, _ = select.select([proc.stdout], [], [], 0.6)
                    if rlist:
                        line = proc.stdout.readline().decode("utf-8", errors="ignore").strip()
                        ready = line == "READY"
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
                if ready and proc.poll() is None:
                    new_workers.append(proc)
                    active_displays.append(display)
                else:
                    try:
                        proc.terminate()
                    except OSError:
                        pass
            except OSError:
                continue

        # 2. Optional Wayland clipboard (if wl-copy is installed and Wayland is active)
        wl_copy = shutil.which("wl-copy")
        wayland = discover_wayland_display(user_info["runtime_dir"])
        if wl_copy and wayland:
            env = _build_user_env(user_info, {"WAYLAND_DISPLAY": wayland})
            try:
                proc = subprocess.Popen(
                    [wl_copy, "--type", "image/png"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    preexec_fn=drop_privs,
                )
                if proc.stdin is not None:
                    proc.stdin.write(png_bytes)
                    proc.stdin.close()
                new_workers.append(proc)
                active_displays.append(wayland)
            except OSError:
                pass

        with self._lock:
            self._stop_workers_unlocked()
            self._workers = new_workers
            self._last_png_path = png_path

        if not active_displays:
            return [], "Kein aktives X11/Wayland-Display für Zwischenablage gefunden"
        return active_displays, None

    def capture_to_clipboard(self) -> Dict[str, Any]:
        """Capture a screenshot of the active game and place it in the clipboard."""
        user_info = resolve_user_identity(self._preferred_user)
        x11_targets = discover_x11_targets(user_info["runtime_dir"])

        png_bytes, method, cap_err = self._capture_png(user_info, x11_targets)
        now = time.time()
        if not png_bytes:
            self._logger.warning("Auto-Screenshot fehlgeschlagen: %s", cap_err)
            result = {
                "ok": False,
                "method": method,
                "width": 0,
                "height": 0,
                "bytes": 0,
                "displays": [],
                "error": cap_err or "Screenshot fehlgeschlagen",
            }
            with self._lock:
                self._status.update(
                    {
                        "last_ok": False,
                        "last_method": method,
                        "last_size": None,
                        "last_bytes": 0,
                        "last_displays": [],
                        "last_error": result["error"],
                        "timestamp": now,
                    }
                )
            return result

        dims = parse_png_dimensions(png_bytes)
        width, height = dims if dims else (0, 0)
        displays, clip_err = self._spawn_clipboard_workers(png_bytes, user_info, x11_targets)
        ok = len(displays) > 0 and clip_err is None

        if ok:
            self._logger.info(
                "Spiel-Screenshot (%dx%d, %.1f KB via %s) in Zwischenablage gelegt (%s).",
                width,
                height,
                len(png_bytes) / 1024.0,
                method,
                ", ".join(displays),
            )
        else:
            self._logger.warning("Zwischenablage fehlgeschlagen: %s", clip_err)

        result = {
            "ok": ok,
            "method": method,
            "width": width,
            "height": height,
            "bytes": len(png_bytes),
            "displays": displays,
            "error": clip_err,
        }
        with self._lock:
            self._status.update(
                {
                    "last_ok": ok,
                    "last_method": method,
                    "last_size": f"{width}x{height}" if width and height else None,
                    "last_bytes": len(png_bytes),
                    "last_displays": displays,
                    "last_error": clip_err,
                    "timestamp": now,
                }
            )
        return result

    def close(self) -> None:
        with self._lock:
            self._stop_workers_unlocked()


def _cli_main(argv: Sequence[str]) -> int:
    if len(argv) >= 4 and argv[1] == "--serve-x11":
        png_path = argv[2]
        display = argv[3]
        try:
            with open(png_path, "rb") as fh:
                png_bytes = fh.read()
        except OSError:
            return 1
        return serve_x11_png_clipboard(png_bytes, display)
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli_main(sys.argv))
