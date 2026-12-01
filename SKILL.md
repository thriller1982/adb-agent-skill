---
name: adb-agent-skill
description: Control ADB-connected Android phones and emulators (including Wine/Winlator/games) with pixel-accurate Set-of-Mark (SoM) UI clicking, optional offline OCR, semi-transparent pixel grids, grid crop zoom, fast double-tap/multi-tap, two-finger right-click, and full UTF-8/Chinese/Emoji text input via bundled scrcpy-server. Use whenever controlling an Android device via ADB, clicking UI elements accurately, reading screen layout, or typing non-ASCII text on a phone.
---

# ADB Agent Skill (Precise Click, Multi-Touch, OCR & UTF-8 Text)

Use `scripts/adb_ctrl.py` inside this skill folder instead of raw `adb shell input tap` guesses or `adb shell input text`.

`adb` is resolved automatically from `--adb`, `ADB_PATH`, `PATH`, `ANDROID_HOME` / `ANDROID_SDK_ROOT`, or standard Android SDK install paths.

## Standard Perception-Action Loop

1. **Environment check**:
   ```bash
   python scripts/adb_ctrl.py doctor
   ```

2. **Inspect screen (UI tree + automatic OCR fallback + pixel grid)**:
   ```bash
   python scripts/adb_ctrl.py inspect
   ```
   - Automatically runs local `RapidOCR` (if installed via `requirements-ocr.txt`) when `uiautomator` returns 0 elements (e.g. Winlator/Wine, games, Flutter/WebView).
   - Automatically overlays a semi-transparent pixel coordinate grid onto `som.png` when no elements are detected; pass `--grid` to always overlay it, or `--ocr` to combine UI XML + OCR.
   - Outputs `SOM: .../som.png`, `RAW: .../raw.png`, and a numbered `[id]` element table with exact `center=(x,y)` and `bounds`.

3. **Precise clicking, double-tap, long-press & two-finger right-click**:
   - **By SoM / OCR ID** (supports `--double`, `--right`, `--long-press`):
     ```bash
     python scripts/adb_ctrl.py tap-id 12
     python scripts/adb_ctrl.py tap-id 12 --double
     python scripts/adb_ctrl.py tap-id 12 --right
     ```
   - **By text / `content-desc` / `resource-id`** (auto-falls back to OCR):
     ```bash
     python scripts/adb_ctrl.py tap-match "Search"
     python scripts/adb_ctrl.py tap-match "Game" --double
     ```
   - **Direct coordinates** (`--norm` maps `0..1000` to active screen size):
     ```bash
     python scripts/adb_ctrl.py tap 540 146
     python scripts/adb_ctrl.py double-tap 300 70 --interval 60
     python scripts/adb_ctrl.py multi-tap 300,70 300,70 500,500 --interval 60 --repeat 2
     python scripts/adb_ctrl.py right-click 500 500
     python scripts/adb_ctrl.py right-click 500 500 580 500 --mode hold-tap
     python scripts/adb_ctrl.py long-press 500 500 --duration 650
     ```
   - **Crop zoom with pixel grid** for tiny unlabeled icons:
     ```bash
     python scripts/adb_ctrl.py crop 0 0 1000 350 --norm
     ```

4. **Direct UTF-8 / Chinese / Emoji text typing**:
   ```bash
   python scripts/adb_ctrl.py text "你好世界 Hello 123!" --clear --enter
   ```
   - Uses bundled `assets/scrcpy-server` (v3.1) control channel (`SET_CLIPBOARD` + `paste=True`) by default — zero APK install and no input method switching required.
   - Use `--method adbkeyboard` if a specialized input field blocks clipboard paste and `ADBKeyboard` is installed.

5. **Navigation & gestures**:
   ```bash
   python scripts/adb_ctrl.py swipe 500 800 500 250 --norm
   python scripts/adb_ctrl.py key back
   ```
