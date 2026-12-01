"""Presence: is someone (Eugene, or another agent) using the laptop right now?

The daemon sees every frame, so presence is watched continuously instead of sampled for six
seconds on demand. Ignored, as before: cursor-sized changes (the hardware jiggler, a caret
blink), the taskbar clock, black frames, and changes within own_input_grace of our own input.
Anything else is screen activity; input is refused until the screen has been quiet for
presence_window seconds.

One exception (4 Nov 2026, Huddle L24): Outlook updating itself. New mail moves the rows of the
Inbox list and changes the unread counts with nobody at the laptop. Such a change is an "app
update", not a person, only if ALL of these hold:
  * every changed pixel is inside the configured mail zones (message rows, folder-pane counts,
    status-bar counts): taskbar, ribbon, title bar, reading pane, scrollbars and the rest of the
    screen are unchanged, so the front window did not change and the cursor did not move there;
  * the list change is whole rows (wider than presence_app_row_width of the list), so a cursor or
    typing inside the list still counts as a person, and the rows did not move UP (a scroll);
  * no person-like change happened in the presence window before it;
  * the list did not keep changing (more than presence_app_max_bursts bursts in the window, or a
    burst longer than presence_app_burst_max, counts as a person);
  * OCR confirms Outlook's mail view is in front (presence_app_anchors). Without a verifier the
    change counts as a person: the exception fails closed.
"""
import collections
import threading
import time

from PIL import Image, ImageChops, ImageStat

from .frames import diff_summary


class HumanActive(RuntimeError):
    pass


class Presence:
    def __init__(self, cfg, clock=time.time, verify=None):
        self.cfg = cfg
        self.clock = clock
        self.verify = verify       # verify(frame) -> (ok, why): is Outlook's mail view in front?
        self._lock = threading.Lock()
        self._prev = None
        self._since = None
        self._own_until = 0.0
        self._last_activity = None
        self._app_updates = collections.deque(maxlen=40)
        self._verified = {}        # app-update ts -> (ok, why), checked once each
        self._carets = {}          # thin speck position -> last time it changed (a blinking caret)
        self.events = collections.deque(maxlen=40)

    def own_input(self, extra=0.0):
        """Mark that we just sent input: changes in the next few seconds are ours."""
        with self._lock:
            self._own_until = max(self._own_until, self.clock() + float(self.cfg["own_input_grace"]) + extra)

    def reset(self):
        with self._lock:
            self._prev = None
            self._since = None
            self._app_updates.clear()
            self._verified.clear()

    def feed(self, frame):
        if (frame.health or {}).get("state") in ("black", "uniform"):
            return
        with self._lock:
            prev = self._prev
            self._prev = frame
            if prev is None or prev.size != frame.size:
                self._since = frame.ts
                return
            if frame.ts - prev.ts > 10:
                # A gap (the stream was paused or stalled): what changed during it is unknown, so
                # start watching afresh instead of calling the difference "activity".
                self._since = frame.ts
                return
        d = diff_summary(prev, frame, want_mask=True)
        sb = d.get("small_bbox")
        if not sb:
            return
        if self._only_blink_and_jiggle(d["mask"], sb, frame.ts):
            return
        w, h = sb[2] - sb[0], sb[3] - sb[1]
        if w <= 30 and h <= 40:                    # cursor / jiggler / caret
            return
        if sb[1] >= 505 and sb[0] >= 840:          # taskbar clock and tray, bottom right
            return
        with self._lock:
            ours = frame.ts <= self._own_until
            recent = self._last_activity
        ev = {"ts": round(frame.ts, 2), "changed": d["changed"], "bbox": d["bbox"], "ours": ours}
        if not ours:
            kind, detail = self._classify(prev, frame, d["mask"])
            if kind == "app_update" and recent is not None and \
                    frame.ts - recent["ts"] < float(self.cfg["presence_window"]):
                kind = "person"
                detail = dict(detail, why="mail-list change within %.0fs of other screen activity"
                              % (frame.ts - recent["ts"]))
            ev["kind"] = kind
            ev.update(detail)
        with self._lock:
            self.events.append(ev)
            if ours:
                return
            if ev["kind"] == "app_update":
                self._app_updates.append(ev)
            else:
                self._last_activity = ev

    # ── caret blink ─────────────────────────────────────────────────────────────────────────
    def _only_blink_and_jiggle(self, mask, sb, ts, memory=5.0):
        """True if the change is a blinking text caret, plus at most one cursor-sized speck
        (17 Nov 2026).

        A caret blinking in a focused text box and the hardware jiggler nudging the pointer can
        land in the same frame difference. Each is cursor-sized, but their combined box is tall and
        narrow, so the single-box test called it a person and refused all input while any text box
        had focus. A caret is recognised by blinking: a thin vertical speck that changed at the same
        place within the last `memory` seconds. Pointer moves land somewhere new each time, so two
        pointer-sized specks (a real mouse move) still count as a person."""
        specks = _specks(mask, sb)
        if specks is None:
            return False
        rest = []
        for b in specks:
            bw, bh = b[2] - b[0], b[3] - b[1]
            if bw <= 3 and 3 <= bh <= 15:          # caret-shaped: 1-3 px wide at 960x540
                key = (b[0] // 2, b[1] // 2, b[3] // 2)
                seen = self._carets.get(key)
                self._carets[key] = ts
                if seen is not None and 0 < ts - seen <= memory:
                    continue                       # blinked here a moment ago: a caret
            rest.append(b)
        if len(self._carets) > 64:
            self._carets = {k: v for k, v in self._carets.items() if ts - v <= 30}
        if not rest:
            return True
        if len(rest) == 1 and len(specks) > 1:
            bw, bh = rest[0][2] - rest[0][0], rest[0][3] - rest[0][1]
            return bw <= 30 and bh <= 40           # the jiggler, alongside a known caret
        return False

    # ── app updates ─────────────────────────────────────────────────────────────────────────
    def _zones_small(self, frame, small_size):
        """The configured mail zones in 960x540 coordinates, or None if they do not apply."""
        zones = self.cfg.get("presence_app_zones")
        ref = self.cfg.get("presence_app_frame")
        if not zones or not ref or list(frame.size) != list(ref):
            return None
        if (frame.health or {}).get("state") == "letterboxed":
            return None
        sx = small_size[0] / float(frame.size[0])
        sy = small_size[1] / float(frame.size[1])
        out = {}
        for name, z in zones.items():
            x0, y0 = int(z[0] * sx), int(z[1] * sy)
            x1, y1 = -int(-z[2] * sx // 1), -int(-z[3] * sy // 1)          # ceil
            out[name] = (max(0, x0), max(0, y0), min(small_size[0], x1), min(small_size[1], y1))
        return out

    def _classify(self, prev, frame, mask):
        """("app_update" | "person", detail). Anything not proven to be Outlook updating its own
        mail list or counts is a person."""
        zones = self._zones_small(frame, mask.size)
        if not zones:
            return "person", {}
        sx = frame.size[0] / float(mask.size[0])
        sy = frame.size[1] / float(mask.size[1])

        outside = mask.copy()
        for z in zones.values():
            outside.paste(0, z)
        outside.paste(0, (840, 505, mask.size[0], mask.size[1]))   # the taskbar clock: ignored as before
        ob = outside.getbbox()
        if ob:
            return "person", {"outside": [int(ob[0] * sx), int(ob[1] * sy), int(ob[2] * sx), int(ob[3] * sy)],
                              "why": "changed outside the mail list and counts"}

        changed = [name for name, z in zones.items() if mask.crop(z).getbbox()]
        detail = {"zones": changed}
        z = zones.get("mail_list")
        if z and "mail_list" in changed:
            # Whole rows: most of the changed height must be bands spanning much of the list's width.
            # A cursor or typing inside the list is narrow bands only.
            crop = mask.crop(z)
            min_w = float(self.cfg.get("presence_app_row_width", 0.4)) * (z[2] - z[0])
            bands = _bands(crop)
            wide = narrow = 0
            for y0, y1 in bands:
                bb = crop.crop((0, y0, crop.size[0], y1)).getbbox()
                if (bb[2] - bb[0]) >= min_w:
                    wide += y1 - y0
                elif (bb[2] - bb[0]) * (bb[3] - bb[1]) > 4:    # a 1-2 px speck is noise, not a cursor
                    narrow += y1 - y0
            if not wide or narrow > 0.25 * (wide + narrow):
                return "person", dict(detail, why="a narrow change inside the mail list (cursor or "
                                                  "typing), not whole rows")
            # Rows moving UP is a scroll (new mail pushes rows down). Judged at full resolution on a
            # row profile, because a row is 10.5 px at 960x540 and half-pixel shifts blur the test.
            zf = self.cfg["presence_app_zones"]["mail_list"]
            ry = frame.size[1] / float(mask.size[1])
            moved = _vertical_shift(_row_profile(prev, zf), _row_profile(frame, zf),
                                    int(bands[0][0] * ry), int(bands[-1][1] * ry))
            if moved == "up":
                return "person", dict(detail, why="the mail list scrolled (rows moved up)")
            detail["rows"] = "moved down" if moved == "down" else "changed in place"
        return "app_update", dict(detail, why="Outlook updated its mail list or counts")

    def _app_verdict(self, now, window):
        """Judge the app updates inside the window: (counts as a person?, why, last update)."""
        with self._lock:
            ups = [e for e in self._app_updates if now - e["ts"] < window]
            prev = self._prev
        if not ups:
            return False, None, None
        last = ups[-1]
        bursts = []
        gap = float(self.cfg.get("presence_app_burst_gap", 2.0))
        for e in ups:
            if bursts and e["ts"] - bursts[-1][1] <= gap:
                bursts[-1][1] = e["ts"]
            else:
                bursts.append([e["ts"], e["ts"]])
        if len(bursts) > int(self.cfg.get("presence_app_max_bursts", 2)):
            return True, "the Outlook mail list kept changing (%d separate changes in %.0fs)" % (
                len(bursts), window), last
        longest = max(b[1] - b[0] for b in bursts)
        if longest > float(self.cfg.get("presence_app_burst_max", 4.0)):
            return True, "the Outlook mail list kept changing for %.0fs" % longest, last
        key = last["ts"]
        with self._lock:
            got = self._verified.get(key)
        if got is None:
            if self.verify is None or prev is None:
                got = (False, "no way to confirm Outlook is in front")
            else:
                try:
                    got = tuple(self.verify(prev))
                except Exception as e:
                    got = (False, "Outlook check failed: %s" % e)
            with self._lock:
                self._verified[key] = got
                for k in [k for k in self._verified if now - k > 120]:
                    del self._verified[k]
        if not got[0]:
            return True, ("only the mail list and counts changed, but Outlook's mail view could not be "
                          "confirmed in front (%s)" % got[1]), last
        return False, None, last

    # ── verdicts ────────────────────────────────────────────────────────────────────────────
    def report(self, window=None):
        window = float(window or self.cfg["presence_window"])
        now = self.clock()
        with self._lock:
            since, last, prev = self._since, self._last_activity, self._prev
        if prev is None or now - prev.ts > 5:
            since = None                           # not watching now (stream paused or stalled)
        watched = (now - since) if since else 0.0
        age = (now - last["ts"]) if last else None
        active = age is not None and age < window
        app_person, app_why, app_last = (False, None, None) if active else self._app_verdict(now, window)
        app_age = (now - app_last["ts"]) if app_last else None
        if active:
            verdict = "ACTIVE: the screen changed %.0fs ago at %s, not from our input" % (age, last["bbox"])
            if last.get("why"):
                verdict += " (%s)" % last["why"]
            kind = "person"
        elif app_person:
            active = True
            verdict = "ACTIVE: the screen changed %.0fs ago at %s, not from our input: %s" % (
                app_age, app_last["bbox"], app_why)
            kind = "person"
        elif since is None:
            verdict = "UNKNOWN: not watching (capture paused or no live picture)"
            kind = None
        elif watched < window:
            verdict = "UNKNOWN: only %.0fs of history (need %.0fs)" % (watched, window)
            kind = None
        else:
            verdict = "quiet for %s" % ("%.0fs" % age if age is not None else "all %.0fs watched" % watched)
            kind = "quiet"
            if app_last:
                verdict += " (mail-list change only, %.0fs ago: Outlook updated itself, not a person)" % app_age
                kind = "mail_list_change_only"
        return {"active": active, "verdict": verdict, "kind": kind, "window": window,
                "watched_for": round(watched, 1),
                "last_activity_age": round(age, 1) if age is not None else None,
                "last_activity": last,
                "app_update_age": round(app_age, 1) if app_age is not None else None,
                "app_update": app_last}

    def require_quiet(self, window=None, wait_history=True):
        """Raise HumanActive unless the screen has been quiet for `window` seconds. If the stream is
        too young to know, wait (up to `window`) for enough history first."""
        window = float(window or self.cfg["presence_window"])
        r = self.report(window)
        if not r["active"] and r["watched_for"] < window and wait_history:
            deadline = self.clock() + window - r["watched_for"] + 1
            while self.clock() < deadline:
                time.sleep(0.5)
                r = self.report(window)
                if r["active"] or r["watched_for"] >= window:
                    break
        if r["active"]:
            raise HumanActive("someone appears to be using the laptop (%s). Not sending input; try later."
                              % r["verdict"])
        if r["watched_for"] < window:
            raise HumanActive("cannot confirm the laptop is idle: %s" % r["verdict"])
        return r


def _specks(mask, sb, limit=4, gap=8, max_w=30, max_h=40):
    """The separate cursor-sized specks of a change (boxes in mask coordinates), or None if there
    are more than `limit` or any is bigger than a cursor."""
    crop = mask.crop(tuple(sb))
    out = []
    for y0, y1 in _bands(crop, gap):
        band = crop.crop((0, y0, crop.size[0], y1))
        for x0, x1 in _bands(band.transpose(Image.Transpose.TRANSPOSE), gap):
            bb = band.crop((x0, 0, x1, band.size[1])).getbbox()
            if not bb:
                continue
            box = (sb[0] + x0 + bb[0], sb[1] + y0 + bb[1], sb[0] + x0 + bb[2], sb[1] + y0 + bb[3])
            if box[2] - box[0] > max_w or box[3] - box[1] > max_h:
                return None
            out.append(box)
            if len(out) > limit:
                return None
    return out


def _bands(mask, gap=3):
    """Vertical bands (y0, y1) of a change mask that hold changed pixels; rows closer than `gap`
    are merged."""
    w, h = mask.size
    out = []
    for y in range(h):
        if mask.crop((0, y, w, y + 1)).getbbox() is None:
            continue
        if out and y - out[-1][1] <= gap:
            out[-1][1] = y + 1
        else:
            out.append([y, y + 1])
    return [tuple(b) for b in out]


def _row_profile(frame, box, columns=32):
    """The list at full height, squeezed to `columns` greyscale columns: cheap to slide vertically."""
    crop = frame.image().crop(tuple(box)).convert("L")
    return crop.resize((columns, crop.size[1]), Image.BOX)


def _vertical_shift(a, b, y0, y1, max_shift=400):
    """Did the rows y0..y1 move "up", "down", or neither (None)? a = before, b = after: row profiles
    of the list. A move counts only if it explains the change much better than no move."""
    h, w = a.size[1], a.size[0]
    y0, y1 = max(0, y0 - 8), min(h, y1 + 8)
    span = y1 - y0
    if span < 6:
        return None

    def resid(s):
        if s >= 0:
            pa, pb = a.crop((0, y0, w, y1 - s)), b.crop((0, y0 + s, w, y1))
        else:
            pa, pb = a.crop((0, y0 - s, w, y1)), b.crop((0, y0, w, y1 + s))
        return ImageStat.Stat(ImageChops.difference(pa, pb)).mean[0]

    r0 = resid(0)
    if r0 <= 0:
        return None
    best = {}
    for s in range(1, min(max_shift, int(span * 0.4)) + 1):     # keep at least 60% overlap
        for sign, name in ((1, "down"), (-1, "up")):
            r = resid(sign * s)
            if r < best.get(name, float("inf")):
                best[name] = r
    if not best:
        return None
    name = min(best, key=best.get)
    return name if best[name] < 0.5 * r0 else None
