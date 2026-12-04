"""Rebuild Apple Vision's compiled-model cache for this Python, in a fresh process.

Vision compiles its text-recognition models once and keeps them in
~/Library/Caches/<bundle id>/com.apple.e5rt.e5bundlecache (bundle id org.python.python for the
framework Python, shared by every script that uses it). macOS deletes that cache when the disk is
nearly full (4 Dec 2026 00:30, disk 95% full; also 24 Nov). A process that already has the models
loaded then fails every read with e5rt error 13, because one model is reopened from the cache on
each read, and a short-lived script never finishes the 50-second recompile before it is killed.

A fresh process that is allowed to finish puts the files back, and the running daemon recovers
without a restart. That is all this does. Run by the daemon (routec.ocr.OCR.start_repair) or by
hand: python -m routec.ocr_warm
"""
import glob
import os
import re
import shutil
import sys
import time


def cache_root():
    bundle = None
    try:
        from Foundation import NSBundle
        bundle = NSBundle.mainBundle().bundleIdentifier()
    except Exception:
        pass
    return os.path.expanduser("~/Library/Caches/%s/com.apple.e5rt.e5bundlecache" % (bundle or "org.python.python"))


def clean_stale_tmp(root, min_age=900):
    """Remove half-built model folders left by processes that were killed mid-compile."""
    removed = 0
    for path in glob.glob(os.path.join(root, "*", "*", "*.tmp.*_*.bundle")):
        m = re.search(r"\.tmp\.(\d+)_", os.path.basename(path))
        if not m:
            continue
        try:
            os.kill(int(m.group(1)), 0)
            continue                               # that process is still running: leave it alone
        except ProcessLookupError:
            pass
        except PermissionError:
            continue
        try:
            if time.time() - os.path.getmtime(path) < min_age:
                continue
            shutil.rmtree(path)
            removed += 1
        except OSError:
            pass
    return removed


def main():
    t0 = time.time()
    stamp = lambda: time.strftime("%Y-%m-%d %H:%M:%S")
    from .ocr import VisionEngine, probe_image
    root = cache_root()
    try:
        n = clean_stale_tmp(root)
        if n:
            print("%s ocr_warm: removed %d half-built model folders in %s" % (stamp(), n, root), flush=True)
    except Exception as e:
        print("%s ocr_warm: cleanup skipped (%s)" % (stamp(), e), flush=True)
    try:
        lines = VisionEngine().lines(probe_image())
    except Exception as e:
        print("%s ocr_warm: FAILED after %.1fs: %s" % (stamp(), time.time() - t0, e), flush=True)
        return 1
    print("%s ocr_warm: ok in %.1fs, read %r" % (stamp(), time.time() - t0, " ".join(l["text"] for l in lines)[:60]),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
