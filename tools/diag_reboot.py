"""Route C diagnostic 3: close Start, read the KMBox's own button state, restart the box, retest."""
import os
import sys
import time

from PIL import Image, ImageChops

import diag_click as d
from routec import lease
from routec.kmbox import KMBox, KMBoxError

c, cfg, say = d.c, d.cfg, d.say
OWNER = "claude-diag"
REGION = [0, 900, 1700, 1180]


def grab(name):
    p = os.path.join(d.OUT, name + ".png")
    s, b = c.call("POST", "/grab", {"path": p, "box": REGION})
    if s != 200:
        raise RuntimeError("grab failed: %s" % b)
    return Image.open(p).convert("RGB")


def frac(a, b, thr=14):
    x = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > thr else 0)
    return round(x.histogram()[255] / float(a.size[0] * a.size[1]), 4)


def start_is_open():
    s, b = c.call("POST", "/find", {"text": "Pinned", "box": [0, 1100, 1400, 500], "fresh": True})
    return s == 200 and bool(b.get("hits"))


def main():
    lease.take(cfg["lease_file"], OWNER, 6)
    km = KMBox(cfg, log=lambda *a: say(log=" ".join(str(x) for x in a)))
    try:
        if not d.wait_port_free():
            say(abort="daemon is holding the KMBox port")
            return 1
        km.open()
        km.scale = km.last_scale() or 2.005
        km._warmup()
        time.sleep(0.4)
        if start_is_open():
            km.send("km.press('esc')", 0.1)
            time.sleep(1.2)
        say(step="Start closed", open_now=start_is_open())

        for q in ("km.left()", "km.right()", "km.middle()", "km.lock_ml()", "km.lock_mr()", "km.lock_mm()"):
            try:
                say(query=q, reply=km.send(q, 0.1))
            except KMBoxError as e:
                say(query=q, error=str(e)[:160])

        def click_test(label):
            km.moveto(*d.START)
            time.sleep(0.4)
            km.send("km.left(1)", 0.08)
            km.send("km.left(0)", 0.15)
            time.sleep(1.6)
            opened = start_is_open()
            say(test=label, start_opened=opened)
            if opened:
                km.send("km.press('esc')", 0.1)
                time.sleep(1.2)
                say(test=label, closed_again=not start_is_open())
            return opened

        click_test("left click before restart")

        say(step="restarting the KMBox")
        try:
            km.port.write(b"km.reboot()\r\n")
        except Exception as e:
            say(reboot_write=str(e))
        km.close()
        time.sleep(10)
        for attempt in range(8):
            try:
                km.open()
                break
            except Exception as e:
                say(reopen_attempt=attempt, error=str(e)[:120])
                time.sleep(3)
        say(after_restart=km.version)
        time.sleep(4)                              # let Windows re-attach the mouse and keyboard
        km.scale = km.last_scale() or 2.005
        km._warmup()
        time.sleep(0.5)
        for q in ("km.left()", "km.lock_ml()"):
            try:
                say(query=q, reply=km.send(q, 0.1))
            except KMBoxError as e:
                say(query=q, error=str(e)[:160])
        ok = click_test("left click after restart")
        if not ok:
            ok2 = click_test("left click after restart, second try")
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
