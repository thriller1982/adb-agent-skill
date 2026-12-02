---
name: adb-agent-skill
description: Control ADB-connected Android phones and emulators (including Wine/Winlator/games) with pixel-accurate Set-of-Mark (SoM) clicking, optional offline OCR, pixel coordinate grids, fast double-tap/multi-tap, two-finger right-click, UTF-8/Chinese text input via bundled scrcpy-server, and an importable Python batch API. Use whenever automating or inspecting an Android device via ADB, clicking UI elements accurately, writing batch UI workflows, or typing non-ASCII text on a phone.
---

# ADB Agent Skill

Use `scripts/adb_ctrl.py` as a black-box CLI (or `import adb_ctrl` in Python for batch loops). Run `python scripts/adb_ctrl.py --help` first instead of reading the script source into context.

## Decision Tree

```
Task on Android device?
├─ Single step / exploration (1–4 actions)
│   └─ inspect -> tap-id / tap-match --cached / double-tap / text / key
│
├─ Multi-step sequence in one round (e.g. move cursor + double-tap + re-inspect)
│   └─ Use `chain` so adb + scrcpy-server initialize once:
│      python scripts/adb_ctrl.py chain "swipe 1000 500 880 419" "wait 0.3" "double-tap 1000 500" "wait 2" "inspect --no-xml"
│
├─ Repetitive / polling loop (e.g. exporting albums, scrolling lists, waiting for dialogs)
│   └─ Reconnaissance (`inspect --xml-only`), then write a Python script importing `adb_ctrl`
│      with semantic `find_nodes()` (`resource_id` + `text`) and `ScrcpyControlSession`.
│      See `references/batch-automation.md`.
│
└─ Game / Wine / Winlator / SurfaceView (UI XML has 0 elements)
    └─ Pass `--no-xml` on `inspect` (skips useless XML dump; auto-enables RapidOCR + pixel grid `som.png`).
       See `references/wine-and-ocr.md`.
```

## Core CLI Commands

```bash
python scripts/adb_ctrl.py doctor                    # Check adb, scrcpy-server, Pillow, OCR, device
python scripts/adb_ctrl.py inspect                   # FOCUS + UI XML/OCR + SoM + auto-grid when XML=0
python scripts/adb_ctrl.py inspect --xml-only        # Fast UI XML dump only (no screenshot; for polling)
python scripts/adb_ctrl.py inspect --no-xml          # Fast OCR + pixel grid only (for Winlator/games)
python scripts/adb_ctrl.py tap-id 12                 # Tap SoM/OCR [id] (--double, --right, --long-press, --strict)
python scripts/adb_ctrl.py tap-match "D:" --cached --double   # Instant match from last inspect (no re-OCR)
python scripts/adb_ctrl.py text "你好世界 123!" --clear --enter   # UTF-8 via scrcpy-server (no APK/IME switch)
python scripts/adb_ctrl.py chain "swipe 500 800 500 300 --norm" "wait 0.5" "inspect"
```

## Safety Guidelines (Why They Matter)

- **Avoid `ShareSheet` (`ChooserActivity` / `ResolverActivity`) as an automation route**: System share sheets place recent chat contacts and quick-send targets (`QQ`, `WeChat`) right in the top row — one shifted coordinate or race popup can send private data irreversibly. Prefer in-app export, local file managers, or `adb pull`. If `inspect` shows `FOCUS_WARNING` or an unexpected share popup appears, exit immediately with `python scripts/adb_ctrl.py key back` instead of tapping the popup.
- **Prefer semantic matching over blind coordinates in batches**: UI lists shift and popups appear mid-run. Matching by `resource_id` + `text` (via `find_nodes()` or `tap-match`) stays accurate even if rows scroll.
- **Confirm irreversible actions**: Before triggering `[WARN:high-risk]` targets (sharing, sending messages, payments, deleting/uninstalling), verify it matches the user's explicit intent; pass `--strict` when running unattended `tap-id` commands that should abort on unexpected focus changes.

## Practical Gotchas

- **Winlator Trackpad vs. Touchscreen mode**: In Winlator's default **Relative Trackpad** mode, tapping `(x, y)` clicks at the **current Wine cursor** instead of moving it there. Use the pixel grid on `som.png` to estimate `(dx, dy)` and `swipe` to move the cursor first, then click/double-tap anywhere (all inside one `chain` call).
- **Avoid redundant OCR/screencap**: After `inspect`, pass `--cached` to `tap-match` instead of re-capturing, and use `chain` to bundle `action + wait + inspect --no-xml` in a single process.
- **Multi-user / privacy spaces (`User 0` vs `User 666` / `999`)**: Unrooted `adb` runs as `User 0` and cannot `adb pull` isolated privacy-space files directly from `/storage/emulated/666`, even though `uiautomator` can automate apps inside that space. Export/move files to `User 0` via the app's UI before pulling.
- **Long batch tasks lock the screen**: Idle timeout locks the phone and exits privacy spaces mid-batch. Call `client.keep_awake_ping()` periodically during long waits.
