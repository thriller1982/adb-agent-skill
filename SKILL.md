---
name: adb-agent-skill
description: Control ADB-connected Android phones and emulators (including Wine/Winlator/games) with pixel-accurate Set-of-Mark (SoM) clicking, optional offline OCR, pixel coordinate grids, fast double-tap/multi-tap, two-finger right-click, UTF-8/Chinese text input via bundled scrcpy-server, and an importable Python batch API. Use whenever automating or inspecting an Android device via ADB, clicking UI elements accurately, writing batch UI workflows, or typing non-ASCII text on a phone.
---

# ADB Agent Skill

Use `scripts/adb_ctrl.py` as a black-box CLI for single steps, or `import adb_ctrl` in Python for multi-step batch workflows. Run `python scripts/adb_ctrl.py --help` first instead of reading the script source into context.

## Decision Tree

```
Task on Android device?
├─ Single step / exploration (1–4 actions)
│   └─ Use CLI: inspect -> tap-id / tap-match / double-tap / text / key
│
├─ Batch / repetitive / polling loop (e.g. exporting albums, scrolling lists, waiting for progress)
│   └─ Reconnaissance first (`inspect --xml-only`), then write a Python script importing `adb_ctrl`
│      using semantic `find_nodes()` (`resource_id` + `text`) and `ScrcpyControlSession`.
│      See `references/batch-automation.md`.
│
└─ Game / Wine / Winlator / SurfaceView (XML returns 0 elements)
    └─ Use `inspect --grid` (auto-runs RapidOCR if installed), `crop`, `double-tap`, `right-click`.
       See `references/wine-and-ocr.md`.
```

## Core CLI Commands

```bash
python scripts/adb_ctrl.py doctor                    # Check adb, scrcpy-server, Pillow, OCR, device
python scripts/adb_ctrl.py inspect                   # FOCUS + UI XML/OCR + SoM (som.png) + auto-grid
python scripts/adb_ctrl.py inspect --xml-only        # Fast UI XML dump only (skip screenshot; great for polling)
python scripts/adb_ctrl.py tap-id 12                 # Tap SoM/OCR [id] (--double, --right, --long-press, --strict)
python scripts/adb_ctrl.py tap-match "Search"        # Match UI XML or OCR element semantically
python scripts/adb_ctrl.py text "你好世界 123!" --clear --enter   # UTF-8 via scrcpy-server (no APK/IME switch)
python scripts/adb_ctrl.py swipe 500 800 500 250 --norm
python scripts/adb_ctrl.py key back
```

## Safety Guidelines (Why They Matter)

- **Avoid `ShareSheet` (`ChooserActivity` / `ResolverActivity`) as an automation route**: System share sheets place recent chat contacts and quick-send targets (`QQ`, `WeChat`) right in the top row — one shifted coordinate or race popup can send private data irreversibly. Prefer in-app export, local file managers, or `adb pull`. If `inspect` shows `FOCUS_WARNING` or an unexpected share popup appears, exit immediately with `python scripts/adb_ctrl.py key back` instead of tapping the popup.
- **Prefer semantic matching over blind coordinates in batches**: UI lists shift and popups appear mid-run. Matching by `resource_id` + `text` (via `find_nodes()` or `tap-match`) stays accurate even if rows scroll, whereas hardcoded `[id]` numbers or pixels can misclick.
- **Confirm irreversible actions**: Before triggering `[WARN:high-risk]` targets (sharing, sending messages, payments, deleting/uninstalling), verify it matches the user's explicit intent; pass `--strict` when running unattended `tap-id` commands that should abort on unexpected focus changes.

## Practical Gotchas

- **Multi-user / privacy spaces (`User 0` vs `User 666` / `999`)**: Unrooted `adb` runs as `User 0` and cannot `adb pull` isolated privacy-space files directly from `/storage/emulated/666`, even though `uiautomator` can read and automate apps running inside that space. Export/move files to `User 0` via the app's UI (e.g. compress + move out) before pulling.
- **Long batch tasks lock the screen**: Idle screen timeout will lock the device and exit privacy spaces mid-batch. Call `client.keep_awake_ping()` periodically during long transfers or compression waits.
- **Never read `adb_ctrl.py` blindly**: Call `--help` or read `references/batch-automation.md` for the Python API signatures.
