"""Route C click diagnostic. Tests ways of clicking the Start button (harmless) and reports which
ones Windows accepts. Talks to the KMBox directly, so it holds the input lease while it runs and
stops if the screen changes for any reason other than its own input."""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from PIL import Image, ImageChops  # noqa: E402

from routec import config, lease  # noqa: E402
from routec.cli import Client  # noqa: E402
from routec.kmbox import KMBox, KMBoxError  # noqa: E402

cfg = config.load()
c = Client(cfg)
OUT = os.path.join(cfg["snapshot_dir"], "diag")
os.makedirs(OUT, exist_ok=True)
OWNER = "claude-diag"
START = (31, 2134)
EMPTY = (2000, 2134)          # empty taskbar: an inert place to click
REGION = [0, 900, 1700, 1180]  # where the Start menu / Win+X menu appear
MODS = ["shift-l", "shift-r", "ctr-l", "ctr-r", "alt-l", "alt-r", "gui-l", "gui-r"]
mark = [time.time()]


def say(**kw):
    print(json.dumps(kw, default=str), flush=True)


def grab(name):
    p = os.path.join(OUT, name + ".png")
    s, b = c.call("POST", "/grab", {"path": p, "box": REGION})
    if s != 200:
        raise RuntimeError("grab failed: %s" % b)
    return Image.open(p).convert("RGB")


def frac(a, b):
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 40 else 0)
    return round(d.histogram()[255] / float(a.size[0] * a.size[1]), 4)


def other_activity():
    s, b = c.call("GET", "/presence")
    la = b.get("last_activity")
    return bool(la and la["ts"] > mark[0] + 0.5), b.get("verdict")


def wait_port_free():
    for _ in range(30):
        s, b = c.call("POST", "/status", {})
        if not b["kmbox"]["open"]:
            return True
        time.sleep(1)
    return False


def main():
    s, b = c.call("GET", "/presence")
    say(step="presence", verdict=b.get("verdict"))
    if b.get("active") or b.get("watched_for", 0) < 15:
        say(abort="laptop not confirmed idle")
        return 1
    lease.take(cfg["lease_file"], OWNER, 6)
    km = KMBox(cfg, log=lambda *a: say(log=" ".join(str(x) for x in a)))
    try:
        if not wait_port_free():
            say(abort="daemon is holding the KMBox port")
            return 1
        km.open()
        for q in ("km.mode()", "km.getpos()"):
            try:
                say(query=q, reply=km.send(q, 0.1))
            except KMBoxError as e:
                say(query=q, error=str(e))
        km.scale = km.last_scale() or 2.005
        say(scale=km.scale)

        def press(kind):
            if kind == "native":
                km.send("km.click(0,1)", 0.15)
            elif kind == "hold":
                km.send("km.left(1)", 0.3)
                km.send("km.left(0)", 0.15)
            else:
                km.send("km.left(1)", 0.06)
                km.send("km.left(0)", 0.15)

        def release_all():
            for bname in ("left", "right", "middle"):
                km.send("km.%s(0)" % bname, 0.03)
            for m in MODS:
                km.send("km.up(%r)" % m, 0.03)

        def variant(name, prep=None, kind="plain", wait=0.0, nudge=False, target=START):
            busy, verdict = other_activity()
            if busy:
                say(abort="screen changed from something else", verdict=verdict)
                raise SystemExit(1)
            before = grab(name + "_a")
            if prep:
                prep()
            km.moveto(*target)
            if wait:
                time.sleep(wait)
            if nudge:
                km.send("km.move(1,0)", 0.05)
                km.send("km.move(-1,0)", 0.05)
                time.sleep(0.1)
            press(kind)
            time.sleep(1.3)
            after = grab(name + "_b")
            f = frac(before, after)
            opened = f > 0.08
            closed = None
            if opened:                                # close it the same way it opened
                km.moveto(*target)
                press(kind)
                time.sleep(1.3)
                closed = frac(before, grab(name + "_c")) < 0.02
                if not closed:
                    km.send("km.press('esc')", 0.1)
                    time.sleep(1.0)
                    closed = frac(before, grab(name + "_d")) < 0.02
            time.sleep(1.5)
            mark[0] = time.time()
            say(variant=name, change=f, start_menu_opened=opened, closed_again=closed)
            return opened

        results = {}
        results["1 normal click (as routec does it)"] = variant("v1")
        results["2 release all buttons and modifiers, then click"] = variant("v2", prep=release_all)
        results["3 firmware's own click command"] = variant("v3", kind="native")
        results["4 hold the button 0.3s"] = variant("v4", kind="hold")
        results["5 wait 2s after arriving, then click"] = variant("v5", wait=2.0)
        results["6 nudge 1px after arriving, then click"] = variant("v6", nudge=True)
        results["7 normal click again"] = variant("v7")

        # right button on the same target: should open the Win+X menu
        busy, verdict = other_activity()
        if not busy:
            before = grab("r_a")
            km.moveto(*START)
            km.send("km.right(1)", 0.06)
            km.send("km.right(0)", 0.15)
            time.sleep(1.3)
            f = frac(before, grab("r_b"))
            results["8 right-click Start"] = f > 0.02
            km.moveto(*EMPTY)
            press("plain")
            time.sleep(1.2)
            still = frac(before, grab("r_c"))
            if still > 0.02:
                km.send("km.press('esc')", 0.1)
                time.sleep(1.0)
                still = frac(before, grab("r_d"))
            say(variant="right", change=f, menu_closed=still < 0.02)
        say(summary=results)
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
