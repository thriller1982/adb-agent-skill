---
name: adb-agent-skill
description: Control ADB-connected Android phones and emulators (including Wine/Winlator/games) with pixel-accurate Set-of-Mark (SoM) UI clicking, optional offline OCR, semi-transparent pixel grids, grid crop zoom, fast double-tap/multi-tap, two-finger right-click, and full UTF-8/Chinese/Emoji text input via bundled scrcpy-server. Use whenever controlling an Android device via ADB, clicking UI elements accurately, reading screen layout, or typing non-ASCII text on a phone.
---

# ADB Agent Skill (Precise Click, Multi-Touch, OCR & UTF-8 Text)

Use `scripts/adb_ctrl.py` inside this skill folder instead of raw `adb shell input tap` guesses or `adb shell input text`.

`adb` is resolved automatically from `--adb`, `ADB_PATH`, `PATH`, `ANDROID_HOME` / `ANDROID_SDK_ROOT`, or standard Android SDK install paths.

## Mandatory Safety Rules (Prevent Misclicks & Unintended Sharing)

1. **Verify foreground (`FOCUS:`) before every tap**: Always inspect the latest `FOCUS:` line and `som.png` / `ELEMENTS` table. Never chain blind coordinate taps across transitions without re-running `inspect`.
2. **Do NOT trigger external/irreversible actions unasked**: Never tap Share (`分享` / `转发`), social apps (`QQ` / `微信` / `微博` / `朋友圈`), Send (`发送` / `发布`), Payment (`支付` / `转账` / `下单`), Delete/Uninstall (`删除` / `卸载` / `注销`), or `[WARN:high-risk]` elements unless the user explicitly requested that exact action. When a task involves sending, sharing, paying, or deleting, pause and confirm with the user before the final irreversible tap unless explicitly instructed to complete it autonomously.
3. **Accidentally opened a ShareSheet or wrong app? Back out immediately**: If `inspect` reports `FOCUS_WARNING` (`ChooserActivity` / `ResolverActivity`) or you unexpectedly see a "Share to / 分享到 / QQ / WeChat" sheet when not performing a share task, **do NOT tap anywhere on the popup to dismiss it** (recent contacts or quick-share icons sit right where close/back gestures miss). Immediately run:
   ```bash
   python scripts/adb_ctrl.py key back
   ```
   and re-run `inspect` to confirm you are back in the intended app.
4. **Built-in script guardrails & `--force`**: `tap-id` / `tap-match` automatically block clicks if the foreground window changed since the last `inspect` (popup/ad race protection), if a System ShareSheet is active, or if the element is tagged `[WARN:high-risk]`. **Never pass `--force` blindly** — only use `--force` after verifying the screen and confirming the user explicitly asked for that specific action.

## Standard Perception-Action Loop

1. **Environment check**:
   ```bash
   python scripts/adb_ctrl.py doctor
   ```

2. **Inspect screen (foreground focus + UI tree + OCR fallback + pixel grid)**:
   ```bash
   python scripts/adb_ctrl.py inspect
   ```
   - Prints `FOCUS: <pkg>/<activity>` and flags `[WARN:high-risk]` on sensitive elements.
   - Automatically runs local `RapidOCR` (if installed via `requirements-ocr.txt`) when `uiautomator` returns 0 elements (e.g. Winlator/Wine, games, Flutter/WebView).
   - Automatically overlays a semi-transparent pixel coordinate grid onto `som.png` when no elements are detected; pass `--grid` to always overlay it, or `--ocr` to combine UI XML + OCR.

3. **Precise clicking, double-tap, long-press & two-finger right-click**:
   - **By SoM / OCR ID** (supports `--double`, `--right`, `--long-press`, `--force`):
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
