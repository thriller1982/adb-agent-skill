---
name: adb-agent-skill
description: Control ADB-connected Android phones and emulators with pixel-accurate Set-of-Mark (SoM) UI clicking, grid crop zoom, and full UTF-8/Chinese/Emoji text input via bundled scrcpy-server. Use whenever controlling an Android device via ADB, clicking UI elements accurately, reading screen layout, or typing non-ASCII text on a phone.
---

# ADB Agent Skill (Precise Click & UTF-8 Text)

Use `scripts/adb_ctrl.py` inside this skill folder instead of raw `adb shell input tap` guesses or `adb shell input text`.

`adb` is resolved automatically from `--adb`, `ADB_PATH`, `PATH`, `ANDROID_HOME` / `ANDROID_SDK_ROOT`, or standard Android SDK install paths. Set `ADB_PATH` if your `adb` binary lives in a custom directory (e.g. an emulator folder).

## Standard Perception-Action Loop

1. **Environment check (first time or on error)**:
   ```bash
   python scripts/adb_ctrl.py doctor
   ```

2. **Inspect screen (UI tree + SoM annotated screenshot)**:
   ```bash
   python scripts/adb_ctrl.py inspect
   ```
   - Outputs `SOM: .../som.png`, `RAW: .../raw.png`, and a numbered `[id]` element table with exact `center=(x,y)` and `bounds`.
   - Inspect `som.png` visually whenever UI context or disambiguation is needed.

3. **Precise clicking**:
   - **By SoM ID (preferred)**:
     ```bash
     python scripts/adb_ctrl.py tap-id 12
     ```
   - **By text / `content-desc` / `resource-id`**:
     ```bash
     python scripts/adb_ctrl.py tap-match "Search"
     ```
   - **By normalized coordinates (`0..1000`) for WebView / Game / Canvas** (when `uiautomator` lacks nodes):
     First zoom in with a pixel grid to confirm the exact spot:
     ```bash
     python scripts/adb_ctrl.py crop 0 0 1000 350 --norm
     ```
     Read `crop.png`, then tap exact pixel or normalized coordinates:
     ```bash
     python scripts/adb_ctrl.py tap 540 146
     ```

4. **Direct UTF-8 / Chinese / Emoji text typing**:
   Focus the input box first, then run:
   ```bash
   python scripts/adb_ctrl.py text "你好世界 Hello 123!" --clear --enter
   ```
   - Uses bundled `assets/scrcpy-server` (v3.1) control channel (`SET_CLIPBOARD` + `paste=True`) by default — zero APK install and no input method switching required.
   - Use `--method adbkeyboard` if a specialized input field blocks clipboard paste and `ADBKeyboard` is installed.
   - Omit `--clear` to append; omit `--enter` to avoid submitting.

5. **Navigation & gestures**:
   ```bash
   python scripts/adb_ctrl.py swipe 500 800 500 250 --norm
   python scripts/adb_ctrl.py key back
   ```
