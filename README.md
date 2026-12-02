# adb-agent-skill

English | [简体中文](README.zh-CN.md)

An AI Agent Skill and lightweight CLI toolkit for controlling ADB-connected Android phones and emulators (including **Winlator / Wine / games**) with **pixel-accurate clicking**, **fast double-tap & two-finger right-click**, **optional offline OCR**, and **direct UTF-8 / CJK / Emoji text input** — **without installing any APK on the phone or switching your mobile keyboard**.

## Why This Exists

When LLMs control Android devices via raw `adb`, standard commands hit hard walls:

1. **Imprecise clicking**: Guessing raw `(x, y)` pixels from screenshots misses small icons and breaks across physical vs. override resolutions.
2. **Broken text input**: `adb shell input text` only emulates ASCII key events — Chinese, Japanese, Korean, emojis, spaces, and punctuation are dropped or mangled.
3. **Slow taps & no multi-touch**: Each `adb shell input tap` cold-starts a shell process (`300–800ms`), failing Wine/game double-click thresholds (`< 300ms`), and `adb input` cannot press two points simultaneously for emulator two-finger right-click.
4. **Zero UI nodes in Wine / games**: `uiautomator dump` returns `0` elements on `SurfaceView`-based apps like Winlator or games.

`adb-agent-skill` solves all four cleanly:

| Capability | Solution | Highlights |
| :--- | :--- | :--- |
| **Precise UI Clicking** | `uiautomator` layout tree + **Set-of-Mark (SoM)** numbered boxes | LLM picks `[id]` instead of guessing coordinates |
| **Wine / Game Text Detection** | Optional offline **RapidOCR** (`requirements-ocr.txt`) | Auto-triggers when UI XML is empty (`--ocr` for hybrid mode) |
| **Visual Coordinate Aids** | Whole-screen semi-transparent **pixel grid** (`--grid`) + **`crop`** zoom | Auto-overlays pixel ruler when no UI/OCR elements exist |
| **Fast Double-Tap & Multi-Touch** | Bundled **`scrcpy-server` v3.1** `TYPE_INJECT_TOUCH_EVENT` | `double-tap` (`~60ms`), `multi-tap`, `long-press`, and **two-finger `right-click`** |
| **UTF-8 / Chinese Typing** | Bundled **`scrcpy-server` v3.1** `SET_CLIPBOARD` + `paste=True` | Zero APK install, preserves active IME, handles CJK & Emoji |
| **Batch Python API** | Importable `adb_ctrl` (`dump_ui_tree`, `find_nodes`, `keep_awake_ping`) + `--xml-only` | Write fast semantic loops without per-step screenshots or rigid locks |
| **Safety Guardrails** | `FOCUS:` tracking + ShareSheet warnings + optional `--strict` | Alerts on ShareSheet / `[WARN:high-risk]` targets without blocking normal batches |

## Requirements

- **Python**: 3.10+
- **ADB**: Android Platform Tools (`adb` in `PATH`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `ADB_PATH`, or `--adb`)
- **Core dependency**: `Pillow >= 10.0.0` (only required for rendering SoM / grid / crop images)
- **Optional OCR dependency**: `rapidocr-onnxruntime >= 1.2.3` (for Wine / emulator / game text detection)
- **Target device**: Android phone or emulator with **USB Debugging** enabled

## Quick Start

### 1. Install

```bash
git clone https://github.com/thriller1982/adb-agent-skill.git
cd adb-agent-skill
pip install -r requirements.txt

# Optional: enable offline OCR for Wine / Winlator / games
pip install -r requirements-ocr.txt
```

### 2. Verify Your Environment

```bash
python scripts/adb_ctrl.py doctor
```

Example output:

```text
ADB: /path/to/platform-tools/adb
SCRCPY_SERVER: .../adb-agent-skill/assets/scrcpy-server (90640 bytes)
PILLOW: OK
OCR: RapidOCR (v1) OK
DEVICE: ABC123456789 (Android 15)
SCREEN: Physical size: 1260x2800 | Override size: 1080x2400 | Active: 2400x1080
```

### 3. Typical Agent Workflow

```bash
# 1. Inspect screen (UI XML -> auto OCR fallback -> pixel grid if empty)
python scripts/adb_ctrl.py inspect --grid

# 2. Tap, double-tap, or two-finger right-click element [12]
python scripts/adb_ctrl.py tap-id 12
python scripts/adb_ctrl.py tap-id 12 --double
python scripts/adb_ctrl.py tap-id 12 --right

# 3. Direct coordinates for fast double-tap / multi-tap / two-finger right-click
python scripts/adb_ctrl.py double-tap 300 72 --interval 60
python scripts/adb_ctrl.py multi-tap 300,72 500,200 --interval 60 --repeat 2
python scripts/adb_ctrl.py right-click 500 500

# 4. Type Chinese / UTF-8 / Emoji directly into the focused input box
python scripts/adb_ctrl.py text "你好世界 Hello 123!" --clear --enter
```

## CLI Reference

Global options (must appear before the subcommand):

- `--adb <path>`: Explicit path to `adb` / `adb.exe` (overrides `ADB_PATH` and `PATH`)
- `-s, --serial <serial>`: Target a specific device serial when multiple devices are connected
- `--scrcpy-server <path>`: Explicit path to `scrcpy-server` (overrides bundled `assets/scrcpy-server`)

Subcommands:

| Command | Description | Example |
| :--- | :--- | :--- |
| `doctor` | Check ADB, `scrcpy-server`, Pillow, OCR, and device info | `python scripts/adb_ctrl.py doctor` |
| `inspect` | Screenshot + UI XML / OCR (`--xml-only`, `--no-xml`, `--ocr`, `--grid`) | `python scripts/adb_ctrl.py inspect --no-xml` |
| `tap-id <id>` | Act on `[id]` (`--double`, `--right`, `--long-press`, `--strict`) | `python scripts/adb_ctrl.py tap-id 5 --double` |
| `tap-match <query>` | Match UI XML or OCR (`--cached`, `--ocr`, `--double`, `--right`) | `python scripts/adb_ctrl.py tap-match "Search" --cached` |
| `chain <step> ...` | Run multiple actions + `wait` + `inspect` in one process | `python scripts/adb_ctrl.py chain "swipe 1000 500 880 419" "wait 0.3" "double-tap 1000 500"` |
| `tap <x> <y>` | Single tap (`--norm` for `0..1000`) | `python scripts/adb_ctrl.py tap 500 300 --norm` |
| `double-tap <x> <y>` | Fast `scrcpy` double-tap (`--interval 60`, `--norm`) | `python scripts/adb_ctrl.py double-tap 300 72` |
| `long-press <x> <y>` | Long-press via `scrcpy` (`--duration 650`, `--norm`) | `python scripts/adb_ctrl.py long-press 500 500` |
| `multi-tap <x,y> ...` | Sequential rapid taps (`--interval`, `--repeat`, `--norm`) | `python scripts/adb_ctrl.py multi-tap 100,200 300,400 --repeat 3` |
| `right-click <x> <y> [x2 y2]` | Two-finger tap (`--mode simultaneous\|hold-tap`, `--offset 80`) | `python scripts/adb_ctrl.py right-click 500 500` |
| `swipe <x1> <y1> <x2> <y2>` | Swipe gesture (`--duration <ms>`, `--norm`) | `python scripts/adb_ctrl.py swipe 500 800 500 200 --norm` |
| `crop <x1> <y1> <x2> <y2>` | Crop region & overlay pixel coordinate grid (`--norm`) | `python scripts/adb_ctrl.py crop 0 0 1000 350 --norm` |
| `text <content>` | Type UTF-8 text (`--clear`, `--enter`, `--method`) | `python scripts/adb_ctrl.py text "测试输入" --clear` |
| `key <keycode>` | Send key event (`back`, `home`, `enter`, `del`, `paste`, ...) | `python scripts/adb_ctrl.py key back` |

## Environment Variables

- `ADB_PATH`: Custom path to `adb` / `adb.exe` (useful for sharing the exact `adb.exe` used by QtScrcpy or an emulator to avoid `5037` daemon conflicts)
- `SCRCPY_SERVER_PATH`: Custom `scrcpy-server` binary path (protocol v3.1 compatible)
- `ANDROID_HOME` / `ANDROID_SDK_ROOT`: Standard Android SDK discovery fallback

## Notes & Known Limitations

- **Emulator touchpad vs. touchscreen mode**: In PC emulators like Winlator, relative touchpad mode treats taps as clicking the current Wine cursor rather than jumping to absolute coordinates; switch the container input to touchscreen mode (or drag the cursor first) if absolute taps do not move the cursor.
- **Clipboard-protected fields**: Some banking/password inputs disable paste events; install [ADBKeyboard](https://github.com/senzhk/ADBKeyBoard) and pass `--method adbkeyboard` for those cases.
- **Dynamic animations**: `uiautomator dump` can fail on rapidly animating screens; `inspect` retries with `--compressed` and falls back to OCR + `--grid`.

## License & Attribution

- Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
- Bundles unmodified `scrcpy-server` v3.1 from [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) (Apache-2.0) — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
