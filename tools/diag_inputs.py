"""Route C input diagnostic 2: which kinds of input reach Windows? Hover, keyboard, wheel, and
whether a button-down dismisses an open Start menu. Optional arg 'reboot' restarts the KMBox first."""
import os
import sys
import time

from PIL import Image

import diag_click as d
from routec import lease
from routec.kmbox import KMBox, KMBoxError

c, cfg, say, frac = d.c, d.cfg, d.say, d.frac
OWNER = "claude-diag"
START_REGION = [0, 900, 1700, 1180]
LIST_REGION = [520, 360, 1560, 1700]      # Outlook message list
TASKBAR_LEFT = [0, 2090, 900, 70]


def grab(name, box):
    p = os.path.join(d.OUT, name + ".png")
    s, b = c.call("POST", "/grab", {"path": p, "box": box})
    if s != 200:
        raise RuntimeError("grab failed: %s" % b)
    return Image.open(p).convert("RGB")


def main():
    s, b = c.call("GET", "/presence")
    say(step="presence", verdict=b.get("verdict"))
    if b.get("active") or b.get("watched_for", 0) < 15:
        say(abort="laptop not confirmed idle")
        return 1
    lease.take(cfg["lease_file"], OWNER, 6)
    km = KMBox(cfg, log=lambda *a: say(log=" ".join(str(x) for x in a)))
    try:
        if not d.wait_port_free():
            say(abort="daemon is holding the KMBox port")
            return 1
        km.open()
        if "reboot" in sys.argv:
            say(step="rebooting the KMBox")
            try:
                km.port.write(b"km.reboot()\r\n")
            except Exception as e:
                say(reboot_write=str(e))
            km.close()
            time.sleep(9)
            for attempt in range(6):
                try:
                    km.open()
                    break
                except Exception as e:
                    say(reopen_attempt=attempt, error=str(e)[:120])
                    time.sleep(3)
            say(after_reboot_version=km.version)
            time.sleep(3)                          # let Windows re-attach the HID interfaces
        km.scale = km.last_scale() or 2.005

        # 1. hover: does the Start button light up under the pointer?
        km.moveto(*d.EMPTY)
        time.sleep(0.8)
        away = grab("hover_away", TASKBAR_LEFT)
        km.moveto(*d.START)
        time.sleep(1.0)
        over = grab("hover_over", TASKBAR_LEFT)
        say(test="hover", taskbar_change=frac(away, over))

        # 2. left click on Start (plain), longer look
        before = grab("start_a", START_REGION)
        km.send("km.left(1)", 0.08)
        km.send("km.left(0)", 0.15)
        time.sleep(1.5)
        click_opened = frac(before, grab("start_b", START_REGION)) > 0.08
        say(test="left click Start", opened=click_opened)
        if click_opened:
            km.send("km.left(1)", 0.08)
            km.send("km.left(0)", 0.15)
            time.sleep(1.5)
            say(test="left click Start again", closed=frac(before, grab("start_b2", START_REGION)) < 0.02)

        # 3. keyboard: Windows key opens Start?
        km._warmup()
        time.sleep(0.5)
        before = grab("key_a", START_REGION)
        km.tap("gui-l", hold=0.15)
        time.sleep(1.5)
        f = frac(before, grab("key_b", START_REGION))
        key_opened = f > 0.08
        say(test="Windows key", change=f, opened=key_opened)
        if key_opened:
            # 4. with Start open: does a left button-down on the empty taskbar dismiss it?
            km.moveto(*d.EMPTY)
            km.send("km.left(1)", 0.08)
            km.send("km.left(0)", 0.15)
            time.sleep(1.5)
            still = frac(before, grab("key_c", START_REGION))
            say(test="left click away while Start is open", dismissed=still < 0.02, residual=still)
            if still >= 0.02:
                km.send("km.press('esc')", 0.1)
                time.sleep(1.2)
                still = frac(before, grab("key_d", START_REGION))
                say(test="Esc closes Start", closed=still < 0.02)

        # 5. wheel over the Outlook message list
        km.moveto(1300, 1100)
        time.sleep(0.6)
        before = grab("wheel_a", LIST_REGION)
        for _ in range(3):
            km.send("km.wheel(-1)", 0.25)
        time.sleep(1.0)
        f = frac(before, grab("wheel_b", LIST_REGION))
        say(test="wheel down", change=f, scrolled=f > 0.02)
        for _ in range(3):
            km.send("km.wheel(1)", 0.25)
        time.sleep(1.0)
        say(test="wheel back", residual=frac(before, grab("wheel_c", LIST_REGION)))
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
