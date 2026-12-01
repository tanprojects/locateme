"""Route C diagnostic 5: do button changes only go out with a movement report?
Alternates plain clicks and 'wiggle' clicks (1px move while held, 1px move after release) on Start."""
import sys
import time

import diag_click as d
from routec import lease
from routec.kmbox import KMBox

c, cfg, say = d.c, d.cfg, d.say
OWNER = "claude-diag"


def start_open():
    s, b = c.call("POST", "/find", {"text": "Pinned", "box": [0, 1100, 1400, 500], "fresh": True})
    return s == 200 and bool(b.get("hits"))


def main():
    lease.take(cfg["lease_file"], OWNER, 8)
    km = KMBox(cfg, log=lambda *a: None)
    try:
        if not d.wait_port_free():
            say(abort="daemon is holding the KMBox port")
            return 1
        km.open()
        km.scale = km.last_scale() or 2.005
        km._warmup()
        time.sleep(0.5)

        def esc_until_closed():
            for _ in range(3):
                if not start_open():
                    return True
                km.send("km.press('esc')", 0.12)
                time.sleep(1.3)
            return not start_open()

        say(step="start state", closed=esc_until_closed())

        def plain():
            km.send("km.left(1)", 0.08)
            km.send("km.left(0)", 0.15)

        def wiggle():
            km.send("km.left(1)", 0.04)
            km.send("km.move(1,0)", 0.04)
            km.send("km.move(-1,0)", 0.04)
            km.send("km.left(0)", 0.04)
            km.send("km.move(1,0)", 0.04)
            km.send("km.move(-1,0)", 0.1)

        score = {"plain": [0, 0], "wiggle": [0, 0]}
        for trial in range(3):
            for name, fn in (("plain", plain), ("wiggle", wiggle)):
                km.moveto(*d.START)
                time.sleep(0.5)
                fn()
                time.sleep(1.6)
                opened = start_open()
                score[name][0] += 1
                score[name][1] += 1 if opened else 0
                closed = None
                if opened:                         # a second click of the same kind should close it
                    km.moveto(*d.START)
                    time.sleep(0.4)
                    fn()
                    time.sleep(1.6)
                    closed = not start_open()
                    if not closed:
                        esc_until_closed()
                say(trial=trial, kind=name, start_opened=opened, second_click_closed=closed)
        say(summary={k: "%d of %d opened Start" % (v[1], v[0]) for k, v in score.items()})
        say(end_state_closed=esc_until_closed())
        return 0
    finally:
        try:
            for bname in ("left", "right", "middle"):
                km.send("km.%s(0)" % bname, 0.03)
            km.send("km.move(1,0)", 0.03)
            km.send("km.move(-1,0)", 0.03)
        except Exception:
            pass
        km.close()
        lease.release(cfg["lease_file"], OWNER)
        say(lease="released")


if __name__ == "__main__":
    sys.exit(main())
