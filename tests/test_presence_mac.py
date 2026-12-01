"""Presence: Outlook updating its own mail list is not a person; real input still is.

Run from the RouteC folder:
  /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m unittest discover -s tests -q

The frames are synthetic 3840x2160 pictures laid out like Eugene's Outlook (the zones in config.py
were measured on the 4 Nov 2026 15:01 frames): ribbon, folder pane with counts, message rows,
reading pane, status bar and taskbar. No laptop, capture card or KMBox is used.
"""
import random
import sys
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routec import config                       # noqa: E402
from routec.engine import Engine                # noqa: E402
from routec.frames import Frame                 # noqa: E402
from routec.presence import HumanActive, Presence  # noqa: E402

W, H = 3840, 2160
ROW_Y0, ROW_H, N_ROWS = 372, 42, 40


def cfg(**over):
    c = config.Config(config.DEFAULTS)
    c.update(over)
    return c


def screen(rows=None, count=7, status=1923, cursor=(3000, 1500), ribbon=0, taskbar=0, reading=0,
           typed=0, caret=None, speck=None):
    """An Outlook-like picture. `rows` = ids of the visible message rows, top first."""
    rows = list(range(100, 100 + N_ROWS)) if rows is None else rows
    img = Image.new("RGB", (W, H), (28, 28, 28))
    d = ImageDraw.Draw(img)
    # ribbon and title bar
    for i in range(12):
        d.rectangle((60 + i * 120 + ribbon * 7, 60, 140 + i * 120 + ribbon * 7, 150), fill=(200, 200, 200))
    # folder pane names (left of the counts) and counts
    for i in range(30):
        y = 350 + i * 56
        d.rectangle((80, y, 80 + 150 + (i * 37) % 200, y + 20), fill=(210, 210, 210))
        v = count if i == 1 else i
        d.rectangle((476 - 6 * (1 + v % 6), y, 476, y + 20), fill=(90, 160, 230))
    # message rows: sender, subject and date, each row different
    for k, rid in enumerate(rows):
        y = ROW_Y0 + k * ROW_H
        if y + ROW_H > 2088:
            break
        rnd = random.Random(rid)
        x = 600
        while x < 2400:
            w = rnd.randint(40, 220)
            d.rectangle((x, y + 8, min(x + w, 2470), y + 8 + rnd.randint(10, 22)), fill=(225, 225, 225))
            x += w + rnd.randint(20, 90)
    # reading pane
    for i in range(20):
        d.rectangle((2560, 300 + i * 80 + reading * 9, 3500, 330 + i * 80 + reading * 9), fill=(220, 220, 220))
    # status bar counts
    d.rectangle((12, 2094, 12 + 3 * (status % 100), 2108), fill=(230, 230, 230))
    # taskbar
    d.rectangle((0, 2118, W, H), fill=(40, 40, 50))
    for i in range(8):
        d.rectangle((300 + i * 260 + taskbar * 40, 2125, 500 + i * 260 + taskbar * 40, 2150), fill=(180, 180, 200))
    # something being typed (another app's text box, or a cursor's caret line)
    if typed:
        d.rectangle((1100, 1500, 1100 + typed * 22, 1520), fill=(240, 240, 240))
    # a text caret (2 px wide, 40 px tall at full size) and a stray speck
    if caret:
        d.rectangle((caret[0], caret[1], caret[0] + 3, caret[1] + 40), fill=(255, 255, 255))
    if speck:
        d.rectangle((speck[0], speck[1], speck[0] + 12, speck[1] + 12), fill=(255, 255, 255))
    # the mouse pointer
    cx, cy = cursor
    d.polygon([(cx, cy), (cx, cy + 46), (cx + 12, cy + 34), (cx + 30, cy + 34)], fill=(255, 255, 255),
              outline=(0, 0, 0))
    return img


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Harness:
    """Feeds one frame a second, like the daemon's stream, and reads the verdict."""

    def __init__(self, verify=lambda f: (True, "Outlook mail view in front"), **over):
        self.clock = Clock()
        self.calls = 0

        def counted(f):
            self.calls += 1
            return verify(f)

        self.p = Presence(cfg(**over), clock=self.clock, verify=counted if verify else None)
        self.seq = 0
        self.img = None

    def show(self, img, seconds=1):
        """Show `img` for `seconds` frames, one per second."""
        self.img = img
        for _ in range(int(seconds)):
            self.seq += 1
            f = Frame(self.seq, self.clock.t, (W, H), image=img)
            f.health = {"state": "live"}
            self.p.feed(f)
            self.clock.t += 1.0

    def report(self):
        self.clock.t -= 1.0           # report "now", at the last frame's time
        r = self.p.report()
        self.clock.t += 1.0
        return r


BASE = list(range(100, 100 + N_ROWS))
NEW_MAIL = [99] + BASE[:-1]          # a new message at the top, every row moves down one


class MailListIsAnAppUpdate(unittest.TestCase):
    def test_new_mail_moving_the_inbox_rows_and_counts_is_not_a_person(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL, count=8, status=1924), 6)
        r = h.report()
        self.assertFalse(r["active"], r["verdict"])
        self.assertEqual(r["kind"], "mail_list_change_only")
        self.assertIn("mail-list change only", r["verdict"])
        self.assertEqual(r["app_update"]["rows"], "moved down")
        self.assertIn("mail_list", r["app_update"]["zones"])
        h.p.require_quiet(wait_history=False)            # input would be allowed
        self.assertEqual(h.calls, 1)

    def test_status_bar_count_alone_is_an_app_update(self):
        # 4 Nov 2026 17:14: the only change was "Items / Unread" at [96, 2096, 236, 2108]
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(status=1999), 6)
        r = h.report()
        self.assertFalse(r["active"], r["verdict"])
        self.assertEqual(r["app_update"]["zones"], ["status_counts"])

    def test_two_separate_mails_in_the_window_are_still_app_updates(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL, count=8), 6)
        h.show(screen(rows=[98] + NEW_MAIL[:-1], count=9), 3)
        self.assertFalse(h.report()["active"])

    def test_verified_once_per_update(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL), 3)
        for _ in range(5):
            h.report()
        self.assertEqual(h.calls, 1)


class RealInputStillBlocks(unittest.TestCase):
    def assertPerson(self, h, why=None):
        r = h.report()
        self.assertTrue(r["active"], r["verdict"])
        self.assertTrue(r["verdict"].startswith("ACTIVE"), r["verdict"])
        if why:
            self.assertIn(why, r["verdict"])
        with self.assertRaises(HumanActive):
            h.p.require_quiet(wait_history=False)
        return r

    def test_cursor_moving_across_the_list(self):
        h = Harness()
        h.show(screen(cursor=(1200, 800)), 20)
        h.show(screen(cursor=(1500, 1200)), 3)
        self.assertPerson(h, "narrow change inside the mail list")

    def test_cursor_moving_from_the_reading_pane_to_the_list(self):
        h = Harness()
        h.show(screen(cursor=(3000, 1500)), 20)
        h.show(screen(cursor=(1500, 1200)), 3)
        self.assertPerson(h, "outside the mail list")

    def test_cursor_moving_while_mail_arrives(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL, cursor=(3300, 900)), 3)
        self.assertPerson(h)

    def test_typing(self):
        h = Harness()
        h.show(screen(typed=0), 20)
        for n in range(8, 40, 8):                   # a word or so per frame
            h.show(screen(typed=n), 1)
        self.assertPerson(h)

    def test_window_change_ribbon_and_reading_pane(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL, ribbon=1, reading=1), 3)
        self.assertPerson(h, "outside the mail list")

    def test_taskbar_change_with_the_list(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL, taskbar=1), 3)
        self.assertPerson(h, "outside the mail list")

    def test_scrolling_the_list(self):
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=BASE[3:] + [200, 201, 202]), 3)    # wheel down: rows move up
        self.assertPerson(h, "scrolled")

    def test_scrolling_back_up_after_scrolling_down(self):
        # Rows moving DOWN looks like new mail; it is still a person right after a scroll down.
        h = Harness()
        h.show(screen(), 20)
        h.show(screen(rows=BASE[3:] + [200, 201, 202]), 5)
        h.show(screen(), 13)
        self.assertPerson(h, "other screen activity")

    def test_list_that_keeps_changing(self):
        h = Harness()
        h.show(screen(), 16)
        rows = BASE
        for i in range(3):                                      # three separate bursts in 15 s
            rows = [90 - i] + rows[:-1]
            h.show(screen(rows=rows), 4)
        self.assertPerson(h, "kept changing")

    def test_list_change_soon_after_a_person(self):
        h = Harness()
        h.show(screen(cursor=(3000, 1500)), 20)
        h.show(screen(cursor=(1500, 1200)), 8)                 # a person moves the mouse
        h.show(screen(rows=NEW_MAIL, cursor=(1500, 1200)), 10)  # then the list changes
        r = self.assertPerson(h, "other screen activity")
        self.assertGreaterEqual(r["last_activity_age"], 9)

    def test_outlook_not_confirmed_in_front(self):
        h = Harness(verify=lambda f: (False, "'Send / Receive' not found"))
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL), 3)
        self.assertPerson(h, "could not be confirmed")

    def test_no_verifier_fails_closed(self):
        h = Harness(verify=None)
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL), 3)
        self.assertPerson(h, "could not be confirmed")

    def test_switched_off(self):
        h = Harness(presence_app_zones=None)
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL), 3)
        self.assertPerson(h)

    def test_other_resolution(self):
        h = Harness(presence_app_frame=[1920, 1080])            # zones are for another layout
        h.show(screen(), 20)
        h.show(screen(rows=NEW_MAIL), 3)
        self.assertPerson(h)


class UnchangedBehaviour(unittest.TestCase):
    def test_quiet_screen(self):
        h = Harness()
        h.show(screen(), 20)
        r = h.report()
        self.assertFalse(r["active"])
        self.assertEqual(r["kind"], "quiet")

    def test_jiggler_sized_cursor_move_is_ignored(self):
        h = Harness()
        h.show(screen(cursor=(3000, 1500)), 20)
        h.show(screen(cursor=(3004, 1502)), 3)
        self.assertFalse(h.report()["active"])

    def test_caret_blink_with_jiggler_in_the_same_frame_is_ignored(self):
        # 17 Nov 2026: a caret blinking in Legora's prompt box (2100, 725) and the jiggler nudging
        # the pointer (2100, 1627) in one diff gave a tall, narrow box that read as a person.
        h = Harness()
        a, b = (2100, 1600), (2104, 1602)
        h.show(screen(cursor=a), 20)
        for _ in range(3):                                  # the caret blinks on its own first
            h.show(screen(cursor=a, caret=(2110, 700)), 1)
            h.show(screen(cursor=a), 1)
        for k in range(10):                                 # then blinks while the jiggler nudges
            h.show(screen(cursor=b if k % 2 else a, caret=(2110, 700)), 1)
            h.show(screen(cursor=a if k % 2 else b), 1)
        r = h.report()
        self.assertFalse(r["active"], r["verdict"])

    def test_mouse_move_while_a_caret_blinks_is_a_person(self):
        h = Harness()
        a = (2100, 1600)
        h.show(screen(cursor=a), 20)
        for _ in range(3):
            h.show(screen(cursor=a, caret=(2110, 700)), 1)
            h.show(screen(cursor=a), 1)
        h.show(screen(cursor=(2600, 1000), caret=(2110, 700)), 1)   # a real move: two pointer specks
        h.show(screen(cursor=(2600, 1000)), 1)
        self.assertTrue(h.report()["active"])

    def test_first_caret_with_a_mouse_move_is_a_person(self):
        h = Harness()
        h.show(screen(cursor=(2100, 1600)), 20)
        h.show(screen(cursor=(2106, 1604), caret=(2110, 700), speck=(3700, 800)), 1)
        h.show(screen(cursor=(2100, 1600)), 1)
        self.assertTrue(h.report()["active"])

    def test_our_own_input_is_ours(self):
        h = Harness()
        h.show(screen(), 20)
        h.p.own_input()
        h.show(screen(cursor=(1500, 1200), ribbon=1), 3)
        self.assertFalse(h.report()["active"])

    def test_short_history_is_unknown(self):
        h = Harness()
        h.show(screen(), 5)
        r = h.report()
        self.assertFalse(r["active"])
        self.assertTrue(r["verdict"].startswith("UNKNOWN"))
        with self.assertRaises(HumanActive):
            h.p.require_quiet(wait_history=False)


class OutlookCheck(unittest.TestCase):
    """Engine.outlook_mail_in_front: every anchor must be read by OCR in its box."""

    class Stub:
        def __init__(self, found):
            self.cfg = cfg()
            self.found = found
            self.asked = []

            class O:
                def find(o, img, text, box):
                    self.asked.append((text, box))
                    return ([{"text": text}] if text in found else []), "vision"
            self.ocr = O()

    def test_all_anchors_found(self):
        s = self.Stub({"Send / Receive", "Unread:"})
        ok, why = Engine.outlook_mail_in_front(s, Frame(1, 0, (W, H), image=screen()))
        self.assertTrue(ok, why)
        self.assertEqual([a for a, _ in s.asked], ["Send / Receive", "Unread:"])

    def test_missing_anchor(self):
        s = self.Stub({"Send / Receive"})
        ok, why = Engine.outlook_mail_in_front(s, Frame(1, 0, (W, H), image=screen()))
        self.assertFalse(ok)
        self.assertIn("Unread:", why)


if __name__ == "__main__":
    unittest.main()
