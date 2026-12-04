"""Configuration: defaults that match Eugene's Mac, overridable by a JSON file.

Override file: $ROUTEC_CONFIG, else ~/.config/routec/config.json. Only the keys you set change.
Paths starting with ~ are expanded.
"""
import json
import os
from pathlib import Path

PROXY = "~/Claude/Projects/Proxy"

DEFAULTS = {
    # HTTP API. Loopback only; every API call also needs the token in token_file.
    "host": "127.0.0.1",
    "port": 8790,
    "token_file": "~/Library/Application Support/RouteC/token",

    # Capture: the Elgato 4K X as an AVFoundation (UVC) device, read by one long-lived ffmpeg.
    "ffmpeg": "/opt/homebrew/bin/ffmpeg",
    "device": "Elgato 4K X",
    "video_size": [3840, 2160],      # pinned: a negotiated format drifts to 1080p (17 Sep 2026)
    "pixel_format": "nv12",
    "framerate": 30,                 # what the device is opened at
    "stream_fps": 2,                 # what we keep (ffmpeg's fps filter drops the rest)
    "warmup_seconds": 1.5,           # frames this soon after (re)open can be black; never served
    "stall_seconds": 8,              # no frame for this long -> kill and reopen the stream
    "idle_stop_seconds": 900,        # pause the stream after 15 min unused (~28% of a core while on);
                                     # the next read reopens it in ~2 s. 0 = always on.
    "capture_cmd": None,             # tests: replace the ffmpeg command line entirely
    "obs_fallback": True,            # if the device is locked by OBS, read frames from OBS instead

    # KMBox serial REPL.
    "serial_port": "auto",           # auto = first /dev/cu.usbserial-*
    "serial_baud": 115200,
    "serial_idle_close": 20,         # close the port after this many idle seconds (lets kvm_native.py in)
    "kmbox_set_mode": 1,             # km.mode(1) = USB mode, mouse + keyboard composite (21 Sep 2026)

    # Eugene's work folder; obs_capture.py is borrowed from here for the OBS fallback.
    "proxy_dir": PROXY,

    # Shared with kvm_native.py so the two never fight: same lease file, same scale cache.
    "lease_file": PROXY + "/.kvm-test/route-c.lease",
    "scale_file": PROXY + "/.kvm-test/kvm_state.json",
    "scale_max_age": 1200,
    "scale_range": [0.8, 3.0],       # a "measured" 4.607 on 29 Oct sent clicks to half-coordinates

    # Hard limits.
    "unattended_cutoff": "07:00",    # unattended input leases end here on weekdays
    "presence_window": 15,           # seconds of no human-looking change before input is allowed
    "own_input_grace": 4,            # screen changes this soon after our own input are ours

    # Click health (1 Dec 2026: Windows ignored every button press for hours and sessions typed blind).
    "verify_seconds": 2.5,           # how long to watch for a click's effect before saying "none"
    "dead_click_limit": 2,           # this many clicks in a row with no effect -> typing is refused
    "selftest_point": [31, 2134],    # the Start button (left-aligned taskbar, 3840x2160 at 100%)
    "selftest_text": "Pinned",       # text that is on screen only while the Start menu is open
    # How long the self-test waits for the Start menu to change. On 3 Dec 2026 a busy laptop took
    # about 3.3s from click to the change being read back, and a 3.5s limit failed a healthy click.
    "selftest_wait": 8,
    "selftest_wait_after_restart": 15,   # the first click after a KMBox restart lands late
    "kmbox_reboot_wait": 10,         # seconds for the box to come back after km.reboot()
    "kmbox_reboot_settle": 4,        # then this long for Windows to re-attach its mouse and keyboard

    # Outlook updating itself (new mail moves the Inbox list and the unread counts) is not a person.
    # A change counts as an "app update" only if every changed pixel is inside these zones, the
    # list change is whole rows that did not scroll up, nothing else (taskbar, ribbon, reading pane,
    # cursor elsewhere) changed, and OCR confirms Outlook's mail view is in front. Frame coordinates
    # [x0, y0, x1, y1] for the 3840x2160 laptop picture with Outlook maximised (measured on the
    # 4 Nov 2026 15:01 frames). If the layout moves, changes simply count as a person again.
    # Set "presence_app_zones" to null to switch this off.
    "presence_app_frame": [3840, 2160],
    "presence_app_zones": {
        "mail_list": [510, 362, 2490, 2088],      # message rows (not the column header, not the scrollbar)
        "folder_counts": [430, 330, 484, 2082],   # the [n] / bold unread counts at the right of the folder pane
        "status_counts": [0, 2088, 420, 2112],    # "Items: n  Unread: n" in the status bar
    },
    "presence_app_anchors": [                     # all must be found (OCR, box = x0, y0, x1, y1)
        {"text": "Send / Receive", "box": [0, 40, 1500, 90]},     # Outlook's ribbon
        {"text": "Unread:", "box": [0, 2080, 700, 2120]},         # a mail folder's status bar
    ],
    "presence_app_row_width": 0.4,   # a list change must span this share of the list width (whole rows)
    "presence_app_max_bursts": 2,    # more separate list-change bursts than this in the window = a person
    "presence_app_burst_gap": 2.0,   # changes this close together are one burst
    "presence_app_burst_max": 4.0,   # a burst longer than this (the list kept changing) = a person

    # Where things are written.
    "state_dir": "~/Library/Application Support/RouteC",
    "log_dir": "~/Library/Logs/RouteC",
    # Snapshots go inside the Proxy folder so device_stage_files / Desktop Commander read_file reach them.
    "snapshot_dir": PROXY + "/.kvm-test/routec",
    "snapshot_keep": 60,             # keep only the newest N snapshots (they contain client material)

    # OCR.
    "ocr_engine": "vision",          # vision | tesseract. Tesseract reads are labelled DEGRADED.
    # Vision fails (e5rt error 13) after macOS purges its compiled-model cache; see ocr_warm.py.
    "ocr_recover_seconds": 40,       # a failed read waits this long for the rebuild before using tesseract
    "ocr_recover_step": 2,           # seconds between retries while waiting
    "ocr_check_minutes": 10,         # probe Vision this often so a purge is repaired before it is needed
    "ocr_repair_cmd": None,          # tests: replace the rebuild helper command
    "tesseract": "/opt/homebrew/bin/tesseract",
}

_PATH_KEYS = {"token_file", "proxy_dir", "lease_file", "scale_file", "state_dir", "log_dir", "snapshot_dir",
              "ffmpeg", "tesseract"}


class Config(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as e:
            raise AttributeError(name) from e

    def path(self, key):
        return Path(os.path.expanduser(self[key]))


def config_file():
    env = os.environ.get("ROUTEC_CONFIG")
    return Path(os.path.expanduser(env)) if env else Path.home() / ".config" / "routec" / "config.json"


def load(overrides=None):
    cfg = Config(DEFAULTS)
    f = config_file()
    if f.exists():
        cfg.update(json.loads(f.read_text()))
    if overrides:
        cfg.update(overrides)
    for k in _PATH_KEYS:
        if isinstance(cfg.get(k), str):
            cfg[k] = os.path.expanduser(cfg[k])
    cfg["video_size"] = list(cfg["video_size"])
    return cfg
