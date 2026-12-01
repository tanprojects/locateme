"""Route C diagnostic 4: does any button event reach Windows in any form?"""
import sys
import time

import diag_click as d
from routec import lease
from routec.kmbox import KMBox

c, cfg, say = d.c, d.cfg, d.say
OWNER = "claude-diag"


def seen(text, box):
    s, b = c.call("POST", "/find", {"text": text, "box": box, "fresh": True})
    return s == 200 and bool(b.get("hits"))


def start_open():
    return seen("Pinned", [0, 1100, 1400, 500])


def main():
    s, b = c.call("GET", "/presence")
    say(step="presence", verdict=b.get("verdict"))
    lease.take(cfg["lease_file"], OWNER, 6)
    km = KMBox(cfg, log=lambda *a: None)
    try:
        if not d.wait_port_free():
            say(abort="daemon is holding the KMBox port")
            return 1
        km.open()
        km.scale = km.last_scale() or 2.005
        km._warmup()
        time.sleep(0.5)

        def open_start():
            if not start_open():
                km.tap("gui-l", hold=0.15)
                time.sleep(1.5)
            return start_open()

        def close_start():
            if start_open():
                km.send("km.press('esc')", 0.1)
                time.sleep(1.2)

        for button in ("left", "right", "middle"):
            if not open_start():
                say(test="%s press away from open Start" % button, error="could not open Start with the keyboard")
                continue
            km.moveto(2600, 1300)                  # Outlook's empty reading pane
            time.sleep(0.3)
            km.send("km.%s(1)" % button, 0.1)
            km.send("km.%s(0)" % button, 0.15)
            time.sleep(1.5)
            say(test="%s press away from open Start" % button, start_dismissed=not start_open())
            km.send("km.press('esc')", 0.1)        # closes Start or any menu the press opened
            time.sleep(1.0)
            close_start()

        km.moveto(*d.EMPTY)
        time.sleep(0.3)
        km.send("km.right(1)", 0.1)
        km.send("km.right(0)", 0.15)
        time.sleep(1.5)
        say(test="right-click empty taskbar", menu_shown=seen("Taskbar settings", [1400, 1700, 1400, 440]))
        km.send("km.press('esc')", 0.1)
        time.sleep(1.0)
        say(end_state_start_open=start_open())
        return 0
    finally:
        try:
            for bname in ("left", "right", "middle"):
                km.send("km.%s(0)" % bname, 0.03)
        except Exception:
            pass
        km.close()
        lease.release(cfg["lease_file"], OWNER)
        say(lease="released")


if __name__ == "__main__":
    sys.exit(main())
