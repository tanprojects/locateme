# Route C

A resident driver on the Mac for the Allens laptop: the **Elgato 4K X** reads the screen, the
**KMBox** sends mouse and keyboard. One daemon (`routecd`) owns both devices; everything else,
Claude included, uses the `routec` command.

## Why it exists

Claude kept reporting a "blank screen" when the laptop was plainly on. The old driver
(`Proxy/kvm_native.py`) started a fresh ffmpeg for every read, and that ffmpeg borrowed the
camera permission of whichever shell ran it. From a shell without it, the grab hung or came back
black, and nothing said why. The other causes were black warm-up frames, OBS holding the device,
and stalled pipelines.

Route C fixes those causes structurally:

| Old failure | Route C |
|---|---|
| Shell lacks camera permission: grab hangs or is black | Only the daemon opens the Elgato, under its own fixed identity (`RouteC.app`). Callers need no permission. |
| First frame after opening is black | The stream stays warm; frames inside the warm-up window are never served. |
| Stalled or stale pipeline looks like a blank screen | Watchdog reopens a stalled stream; a read never returns a frame older than about 1.5 s. |
| "Blank" never explained | Every frame carries a verdict: `live`, `black` (laptop asleep or no signal), `uniform`, `letterboxed`. The stream separately names its fault: `no_frames`, `stalled`, `device_busy`, `format_unsupported`, `device_missing`. |
| A timed-out command re-run double-types | Input runs as journalled jobs with ids. Asking again with the same id returns the result and never re-runs. |
| ~230-character typing limit (transport window) | Typing runs in the daemon; the caller waits or polls. No length limit. |

## Install (on the Mac)

```sh
cd ~/Claude/Projects/Proxy/RouteC
./install.sh
```

The installer builds `~/Applications/RouteC.app` (a small launcher that gives the daemon a stable
camera identity), installs the launchd agent `com.ekorre.routec` (starts at login, restarts if it
dies) and links `routec` into `/opt/homebrew/bin`. Approve the one-time camera prompt for RouteC.
Re-running `install.sh` updates the code and keeps the app, so the camera grant survives updates.
`./uninstall.sh` removes it.

Requirements already on the Mac: the Python 3.13 framework build with pyserial, Pillow and PyObjC
(Vision), and Homebrew ffmpeg.

## Use

```sh
routec doctor                      # every check, with the fix for anything wrong
routec status                      # one line: can Claude see the laptop, and if not, why
routec screen [X Y W H]            # OCR lines as "cx cy  text"
routec find "Inbox - Eugene"       # where text is -> click point
routec look [X Y W H]              # JPEG snapshot path to view
routec view --open                 # live view in a browser: exactly what Claude sees

export ROUTEC_OWNER=inbox-sweep
routec lease inbox-sweep 30        # required before any input
routec click 3668 651
routec click-text "Create entry"
routec type "Reviewing Frasers AOA; $1,500 + GST."
routec key ctr-l a
routec run steps.json              # many steps, one job
routec release inbox-sweep         # always, including after a failure
```

Coordinates are capture-frame pixels (3840x2160), the same as `kvm_native.py`, so existing
coordinate tables still apply.

### Batch steps (`routec run`)

Input: `click`, `rclick`, `dclick` (x, y, optional `mods`, `count`), `click_text` (text, `box`,
`index`, `offset`), `move`, `type` (text), `key` (keys), `wheel` (x, y, n, `repeat`).
Reads: `screen`, `ocr`, `find`, `assert`, `refute` (text, `box`), `wait` (text, `timeout`,
`gone`), `wait_change` (`box`, `timeout`), `snapshot`, `presence`, `sleep` (seconds).
Any step can carry `settle` (seconds). Boxes are `[x, y, w, h]`. The whole batch is checked
before anything is sent; the first failed step stops it and the report says how far it got.

### Self-test

`routec selftest` proves clicks reach Windows: it clicks the Start button, confirms by OCR that
the Start menu opened, and closes it. If the click does nothing it tries two recoveries in turn,
pressing and releasing each mouse button in turn (left, middle, right, side1, side2) on an empty
stretch of taskbar, testing after each, then restarting the KMBox. It reports which step worked
and how long the KMBox had been idle, so the pattern behind dead clicks can be found. `routec status` and `routec doctor` show the result
(`clicks: ok | unverified | suspect | failed`).

Background: on 1 Dec 2026 Windows stopped receiving button presses from the KMBox while movement,
wheel and keys still worked. The box reported nothing held or locked. It happened twice that
morning, the second time after 26 idle minutes. Pressing and releasing every button did not help;
restarting the KMBox (`km.reboot()`) fixed it the second time, and the first time clicks returned
within minutes of a restart. Why the box gets into that state is not
known. Until it is, run the self-test at the start of any session that clicks. `tools/diag_*.py`
are the scripts used to narrow it down.

A slow laptop is not a dead click: on 3 Dec 2026 a healthy click took about 3.3 seconds to be read
back and the original 3.5-second limit reported a failure. The test now waits up to 8 seconds
(`selftest_wait`), and 15 after a KMBox restart.

The Start button position is `selftest_point` in the config (default `[31, 2134]`: left-aligned
taskbar, 3840x2160 at 100% scaling). Change it if the laptop's scaling or taskbar alignment changes.

### When OCR says DEGRADED

Vision compiles its models once into `~/Library/Caches/org.python.python/com.apple.e5rt.e5bundlecache`,
shared by every script run with the framework Python. macOS deletes that cache when the disk is
nearly full (4 Dec 2026 00:30 with the disk 95% full; also 24 Nov). The daemon keeps the models in
memory, but one is reopened from the cache on every read, so every read then fails with
`e5rtError ... create_precompiled_compute_operation ... 13`. Short-lived scripts fare no better:
the recompile takes about 50 seconds and they are killed first.

The daemon now handles this itself:

- A failed Vision read starts `routec.ocr_warm` in a fresh process, which rebuilds the cache (and
  removes half-built leftovers). The read waits up to 40 seconds and normally completes on Vision
  (15 seconds when the purge was reproduced). Tesseract is used only if that wait runs out.
- Every 10 minutes the daemon probes Vision with a small test image, so a purge is repaired
  before a session needs OCR.
- `routec ocr-repair` checks and repairs on demand. `routec status` and `routec doctor` show
  `ocr: vision`, or what is wrong and that it is being rebuilt.

Freeing disk space on the Mac removes the trigger.

### Jobs

Every input command prints its job id first. If the call is cut off, run `routec job ID`. Never
re-send the command. A failed job reports `may_have_executed`; when true, read the screen before
doing anything else.

## Safety rules built in

- **Lease**: input needs the Route C lease (same file as `kvm_native.py` and the console, so they
  respect each other). `--unattended` leases taken on a weekday before 07:00 end at 07:00.
- **Presence**: input is refused unless the screen has been quiet for 15 s (ignoring the cursor,
  the jiggler, the caret and the clock), and it is re-checked before every step of a batch.
- **Picture**: no input to a black, blank or letterboxed screen (`routec wake` nudges the mouse
  to wake it).
- **Passwords**: typing is refused while a lock screen or a visible password prompt is on screen.
- **Dead clicks**: every click is checked for an effect. After two in a row with none, typing is
  refused until `routec selftest` passes, so text is never typed blind into whatever has focus.
- **Laurel**: bare `r` and `del` keys are refused (Release and Delete).
- **OCR**: Apple Vision, self-repairing (see below). Tesseract is the last resort and every such
  result says `DEGRADED`.

## Files

| Path | What |
|---|---|
| `routec/capture.py` | persistent ffmpeg stream, watchdog, fault naming, OBS fallback |
| `routec/frames.py` | frame health verdicts, change detection |
| `routec/ocr.py` | Vision OCR (tiled), find, lock-screen detection |
| `routec/kmbox.py` | KMBox serial REPL, pointer, typing (firmware rules from `kvm_native.py`) |
| `routec/engine.py` | pre-flight checks, input steps, batches |
| `routec/jobs.py` | job queue and journal |
| `routec/presence.py` | continuous presence monitor |
| `routec/lease.py` | the shared input lease |
| `routec/server.py` | loopback HTTP API and live view |
| `routec/cli.py` | the `routec` command |
| `macos/` | launcher app source, Info.plist, launchd agent |
| `skill/SKILL.md` | how Claude should drive Route C |
| `tools/` | one-off diagnostic scripts (run on the Mac, from the RouteC folder) |

State: `~/Library/Application Support/RouteC` (token, job journal). Logs: `~/Library/Logs/RouteC`.
Snapshots: `Proxy/.kvm-test/routec` (newest 60 kept; they contain client material).
Settings: `~/.config/routec/config.json` overrides any key in `routec/config.py`.

## Tests

`python3 -m pytest -q` runs the whole stack against a fake ffmpeg and a fake KMBox (Linux or Mac).

## Keeping the Mac and this repository in step

The live copy is `~/Claude/Projects/Proxy/RouteC` on the Mac. Changes made there on 17 and 26 Nov
2026 never reached this repository and had to be recovered. Change the code here, test it, then
copy it to the Mac; if a fix has to be made on the Mac first, bring it back here the same day.
