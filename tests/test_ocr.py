"""Vision repairs itself after macOS purges its compiled-model cache (4 Dec 2026)."""
import os
import subprocess
import sys
import time

from PIL import Image

from routec import ocr_warm
from routec.ocr import DEGRADED, OCR, VISION, probe_image

WORD = {"text": "Inbox", "x": 10, "y": 10, "w": 40, "h": 12}


class PurgedVision:
    """Fails the way Vision does when its model cache is gone, until `flag` exists."""

    def __init__(self, flag):
        self.flag = flag

    def lines(self, pil, fast=False):
        if not os.path.exists(self.flag):
            raise RuntimeError('Vision failed: e5rtError("...create_precompiled_compute_operation...", 13)')
        return [dict(WORD, conf=1.0, words=[dict(WORD)])]


class Tess:
    def lines(self, pil, fast=False):
        w = dict(WORD, text="lnbox")
        return [dict(w, conf=0.5, words=[dict(w)])]


def helper(flag, delay):
    """A stand-in for ocr_warm: 'rebuilds the cache' (creates the flag) after `delay` seconds."""
    return [sys.executable, "-c", "import sys,time; time.sleep(float(sys.argv[2])); open(sys.argv[1],'w').close()",
            flag, str(delay)]


def make(cfg, tmp_path, delay):
    flag = str(tmp_path / "cache-rebuilt")
    cfg["ocr_repair_cmd"] = helper(flag, delay)
    o = OCR(cfg, engine=PurgedVision(flag))
    o._tess = Tess()
    return o, flag


IMG = Image.new("RGB", (200, 60), (255, 255, 255))


def test_read_waits_for_the_rebuild_and_stays_on_vision(cfg, tmp_path):
    o, flag = make(cfg, tmp_path, 0.4)
    lines, label = o.lines(IMG)
    assert label == VISION and lines[0]["text"] == "Inbox"
    st = o.status()
    assert st["state"] == "ok" and st["repairs"] == 1 and st["degraded_reads"] == 0


def test_slow_rebuild_falls_back_once_then_recovers(cfg, tmp_path):
    o, flag = make(cfg, tmp_path, 30)
    lines, label = o.lines(IMG)
    assert label == DEGRADED and lines[0]["text"] == "lnbox"
    st = o.status()
    assert st["engine"] == DEGRADED and st["state"] == "repairing" and "rebuilt" in st["detail"]
    t = time.time()
    assert o.lines(IMG)[1] == DEGRADED
    assert time.time() - t < 0.5                      # later reads do not wait again while it rebuilds
    assert o.health["repairs"] == 1                   # and do not start a second helper
    open(flag, "w").close()                           # the rebuild finishes
    lines, label = o.lines(IMG)
    assert label == VISION and o.status()["state"] == "ok"
    o._repair.kill()


def test_periodic_check_starts_a_repair_without_waiting(cfg, tmp_path):
    o, flag = make(cfg, tmp_path, 0.3)
    t = time.time()
    st = o.check()
    assert time.time() - t < 0.5 and st["state"] == "repairing"
    time.sleep(0.8)
    assert o.check()["state"] == "ok"


def test_probe_image():
    assert probe_image().size == (760, 120)


def test_stale_half_built_models_are_removed(tmp_path):
    d = tmp_path / "26B131" / "MODEL"
    d.mkdir(parents=True)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    old_dead = d / ("X.tmp.%d_123.bundle" % dead.pid)
    new_dead = d / ("Y.tmp.%d_456.bundle" % dead.pid)
    alive = d / ("Z.tmp.%d_789.bundle" % os.getpid())
    final = d / "X.bundle"
    for p in (old_dead, new_dead, alive, final):
        p.mkdir()
    past = time.time() - 3600
    os.utime(old_dead, (past, past))
    os.utime(alive, (past, past))
    assert ocr_warm.clean_stale_tmp(str(tmp_path)) == 1
    assert not old_dead.exists() and new_dead.exists() and alive.exists() and final.exists()
