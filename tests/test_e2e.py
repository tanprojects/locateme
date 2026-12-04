"""Daemon + CLI end to end: fake ffmpeg, fake KMBox, fake OCR, real HTTP, real job queue."""
import json
import os
import threading
import time

import pytest

from routec import cli
from routec.engine import Engine
from routec.server import App, LocalHTTP, make_handler
from conftest import FakePort, set_scene, wait_until


class FakeOCR:
    def __init__(self):
        self.words = [("Inbox", 40, 60), ("Save", 200, 120), ("draft", 240, 120)]

    def lines(self, pil, fast=False):
        f = pil.width / 320.0
        out = []
        for text, x, y in self.words:
            w = {"text": text, "x": int(x * f), "y": int(y * f), "w": int(30 * f), "h": int(10 * f)}
            out.append({"text": text, "x": w["x"], "y": w["y"], "w": w["w"], "h": w["h"], "conf": 1.0, "words": [w]})
        return out


@pytest.fixture
def daemon(cfg, tmp_path, monkeypatch):
    port = FakePort()
    ocr = FakeOCR()
    httpd = LocalHTTP(("127.0.0.1", 0), None)
    cfg["port"] = httpd.server_address[1]
    open(cfg["scale_file"], "w").write(json.dumps({"scale": 1.5, "measured_at": time.strftime("%Y-%m-%dT%H:%M")}))
    eng = Engine(cfg, km_factory=lambda: port, ocr_engine=ocr)
    app = App(cfg, eng)
    httpd.RequestHandlerClass = make_handler(app)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    conf = tmp_path / "config.json"
    conf.write_text(json.dumps({k: v for k, v in cfg.items()}))
    monkeypatch.setenv("ROUTEC_CONFIG", str(conf))
    monkeypatch.setenv("ROUTEC_OWNER", "tester")
    eng.capture.get(timeout=10)
    yield {"cfg": cfg, "port": port, "ocr": ocr, "eng": eng, "app": app}
    httpd.shutdown()
    eng.capture.stop()


def run(capsys, *argv):
    code = cli.main(list(argv))
    o = capsys.readouterr()
    return code, o.out, o.err


def test_status_and_reads(daemon, capsys):
    code, out, err = run(capsys, "status")
    assert code == 0 and out.startswith("OK: live 320x180")
    code, out, err = run(capsys, "screen")
    assert "Inbox" in out and code == 0
    code, out, _ = run(capsys, "find", "Save draft")
    hits = json.loads(out)
    assert len(hits) == 1 and hits[0]["text"] == "Save draft"
    code, out, _ = run(capsys, "look")
    assert os.path.exists(out.strip())


def test_black_screen_is_explained_not_blank(daemon, capsys):
    set_scene(daemon["cfg"], "black")
    wait_until(lambda: daemon["eng"].capture.latest().health["state"] == "black")
    code, out, err = run(capsys, "status")
    assert code == 5 and "LAPTOP PICTURE BLACK" in out
    code, out, err = run(capsys, "screen")
    assert "WARNING: laptop picture is black" in err


def test_input_requires_lease(daemon, capsys):
    code, out, err = run(capsys, "click", "100", "100")
    assert code == 1
    r = json.loads(out)
    assert r["status"] == "refused" and r["code"] == "lease" and r["may_have_executed"] is False
    assert not daemon["port"].commands("km.left")


def test_click_type_and_idempotent_retry(daemon, capsys):
    assert run(capsys, "lease", "tester", "5")[0] == 0
    code, out, err = run(capsys, "click", "300", "150", "--id", "c1")
    r = json.loads(out)
    assert code == 0 and r["ok"] is True, out + err
    assert "km.move(200,100)" in daemon["port"].sent
    n_clicks = len(daemon["port"].commands("km.left(1)"))
    # the transport "timed out", Claude asks again with the same id: nothing is re-sent
    code, out, err = run(capsys, "click", "300", "150", "--id", "c1")
    assert "NOT run again" in err and len(daemon["port"].commands("km.left(1)")) == n_clicks
    code, out, err = run(capsys, "type", "Hello World")
    assert code == 0, out + err
    assert "km.string(' ')" in daemon["port"].sent or "km.string('ello ')" in daemon["port"].sent
    code, out, err = run(capsys, "release", "tester")
    assert code == 0


def test_password_prompt_blocks_typing(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    daemon["ocr"].words = [("Password", 100, 80)]
    before = len(daemon["port"].sent)
    code, out, err = run(capsys, "type", "hunter2")
    r = json.loads(out)
    assert r["code"] == "password_guard" and r["may_have_executed"] is False
    assert not any(c.startswith("km.string") for c in daemon["port"].sent[before:])


def test_presence_blocks_input(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    daemon["cfg"]["presence_window"] = 3
    set_scene(daemon["cfg"], "live2")
    time.sleep(0.4)
    set_scene(daemon["cfg"], "live")
    time.sleep(0.4)
    code, out, err = run(capsys, "click", "10", "10")
    r = json.loads(out)
    assert r["code"] == "human_active", out


def test_batch_with_wait_and_assert(daemon, capsys, tmp_path):
    run(capsys, "lease", "tester", "5")
    steps = [{"do": "assert", "text": "Inbox"}, {"do": "click_text", "text": "Save draft"},
             {"do": "wait", "text": "Inbox", "timeout": 3}, {"do": "refute", "text": "Inbox"},
             {"do": "type", "text": "never typed"}]
    f = tmp_path / "steps.json"
    f.write_text(json.dumps(steps))
    code, out, err = run(capsys, "run", str(f))
    r = json.loads(out)
    assert code == 1 and r["status"] == "failed"
    assert r["partial"]["stopped_at"] == 3
    assert r["may_have_executed"] is False
    assert not any("never" in c for c in daemon["port"].sent)


def test_bad_batch_sends_nothing(daemon, capsys, tmp_path):
    run(capsys, "lease", "tester", "5")
    f = tmp_path / "steps.json"
    f.write_text(json.dumps([{"do": "click", "x": 1, "y": 1}, {"do": "key", "keys": ["r"]}]))
    before = len(daemon["port"].sent)
    code, out, err = run(capsys, "run", str(f))
    assert code == 1 and "Laurel" in err
    assert len(daemon["port"].sent) == before


def test_token_and_host_checks(daemon):
    import urllib.request, urllib.error
    base = "http://127.0.0.1:%d" % daemon["cfg"]["port"]
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/status")
    assert e.value.code == 401
    req = urllib.request.Request(base + "/ping", headers={"Host": "evil.example:80"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403


def test_status_wakes_an_idle_stream(daemon, capsys):
    cap = daemon["eng"].capture
    daemon["cfg"]["idle_stop_seconds"] = 1
    cap._last_client = time.time() - 5
    assert wait_until(lambda: cap.status()["state"] == "idle", 8)
    code, out, err = run(capsys, "status", "--deep")
    assert code == 0 and out.startswith("OK: live"), out
    assert "lock check: not locked" in out


# ── click health (1 Dec 2026: Windows ignored button presses and sessions typed blind) ──────────
def start_menu_on_left_click(daemon, works=lambda: True):
    """Make a left press toggle a fake Start menu, the way a working laptop would."""
    state = {"open": False}

    def on_command(cmd):
        if cmd == "km.left(1)" and works():
            state["open"] = not state["open"]
            words = [w for w in daemon["ocr"].words if w[0] != "Pinned"]
            daemon["ocr"].words = words + ([("Pinned", 40, 100)] if state["open"] else [])
    daemon["port"].on_command = on_command
    return state


def test_dead_clicks_block_typing_until_selftest_passes(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    for _ in range(2):                                  # static screen: the clicks change nothing
        code, out, err = run(capsys, "click", "200", "100")
        assert json.loads(out)["result"]["screen_change"]["effect"] == "none"
    code, out, err = run(capsys, "status")
    assert "clicks: SUSPECT" in out
    before = len(daemon["port"].sent)
    code, out, err = run(capsys, "type", "outlook")
    r = json.loads(out)
    assert code == 1 and r["code"] == "dead_clicks" and r["may_have_executed"] is False
    assert not any("km.string" in c for c in daemon["port"].sent[before:])
    start_menu_on_left_click(daemon)
    code, out, err = run(capsys, "selftest")
    assert code == 0 and out.startswith("PASS: clicks register"), out + err
    code, out, err = run(capsys, "type", "outlook")
    assert code == 0, out + err


def test_force_overrides_the_guard(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    for _ in range(2):
        run(capsys, "click", "200", "100")
    code, out, err = run(capsys, "type", "abc", "--force")
    assert code == 0, out + err


def test_visible_click_resets_the_streak(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    run(capsys, "click", "200", "100")
    daemon["port"].on_command = lambda cmd: set_scene(daemon["cfg"], "live2") if cmd == "km.left(1)" else None
    code, out, err = run(capsys, "click", "200", "100")
    assert json.loads(out)["result"]["screen_change"]["effect"] == "visible"
    daemon["port"].on_command = None
    run(capsys, "click", "200", "100")                  # one dead click after a good one: not suspect
    code, out, err = run(capsys, "type", "abc")
    assert code == 0, out + err


def test_selftest_fails_when_clicks_are_dead(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    code, out, err = run(capsys, "selftest", "--wait", "120")
    assert code == 1 and out.startswith("FAIL: clicks are not registering"), out + err
    sent = daemon["port"].sent
    for cmd in ("km.left(1)", "km.middle(1)", "km.right(1)", "km.side1(1)", "km.side2(1)", "km.reboot()"):
        assert cmd in sent                                       # every recovery step was tried
    code, out, err = run(capsys, "status")
    assert "clicks: FAILED" in out
    code, out, err = run(capsys, "type", "abc")
    assert json.loads(out)["code"] == "dead_clicks"


def test_selftest_recovers_by_releasing_buttons(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    port = daemon["port"]
    start_menu_on_left_click(daemon, works=lambda: "km.middle(0)" in port.sent)
    code, out, err = run(capsys, "selftest", "--wait", "120")
    assert code == 0 and out.startswith("RECOVERED"), out + err
    assert "pressing and releasing the middle mouse button" in out      # it names the button
    assert "km.right(1)" not in port.sent and "km.reboot()" not in port.sent


def test_selftest_no_repair_only_tests(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    code, out, err = run(capsys, "selftest", "--no-repair")
    assert code == 1
    assert "km.middle(1)" not in daemon["port"].sent and "km.reboot()" not in daemon["port"].sent


def start_menu_toggles_late(daemon, delay, works=lambda: True):
    """Like start_menu_on_left_click, but the menu changes `delay` seconds after the press."""
    state = {"open": False}

    def toggle():
        state["open"] = not state["open"]
        words = [w for w in daemon["ocr"].words if w[0] != "Pinned"]
        daemon["ocr"].words = words + ([("Pinned", 40, 100)] if state["open"] else [])

    def on_command(cmd):
        if cmd == "km.left(1)" and works():
            threading.Timer(delay, toggle).start()
    daemon["port"].on_command = on_command


def test_selftest_passes_on_a_slow_laptop(daemon, capsys):
    """3 Dec 2026: a healthy click took about 3.3s to show; the old 3.5s limit called it dead."""
    run(capsys, "lease", "tester", "5")
    daemon["cfg"]["selftest_wait"] = 4
    start_menu_toggles_late(daemon, 1.2)
    code, out, err = run(capsys, "selftest", "--wait", "120")
    assert code == 0 and out.startswith("PASS"), out + err
    assert "km.reboot()" not in daemon["port"].sent and "km.middle(1)" not in daemon["port"].sent


def test_first_click_after_a_restart_may_land_late(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    port = daemon["port"]
    start_menu_toggles_late(daemon, 1.0, works=lambda: "km.reboot()" in port.sent)
    code, out, err = run(capsys, "selftest", "--wait", "120")
    assert code == 0 and out.startswith("RECOVERED") and "restarting the KMBox" in out, out + err


def test_selftest_skips_a_button_the_box_does_not_have(daemon, capsys):
    run(capsys, "lease", "tester", "5")
    port = daemon["port"]
    port.reject = {"km.side1", "km.side2"}
    start_menu_on_left_click(daemon, works=lambda: "km.reboot()" in port.sent)
    code, out, err = run(capsys, "selftest", "--wait", "120")
    assert code == 0 and "restarting the KMBox" in out, out + err
    assert "has no side1 button command" in out


def test_ocr_repair_reports_healthy_vision(daemon, capsys):
    code, out, err = run(capsys, "ocr-repair", "--wait", "5")
    assert code == 0 and "Apple Vision is working" in out, out + err
