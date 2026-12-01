# adb-agent-skill

English | [简体中文](README.zh-CN.md)

An AI Agent Skill and lightweight CLI toolkit for controlling ADB-connected Android phones and emulators with **pixel-accurate clicking** and **direct UTF-8 / CJK / Emoji text input** — **without installing any APK on the phone or switching your mobile keyboard**.

## Why This Exists

When LLMs control Android devices via raw `adb`, two problems repeatedly break automation:

1. **Imprecise clicking**: Asking a multimodal LLM to guess raw pixel `(x, y)` coordinates from screenshots frequently misses small icons, close buttons, or dense lists (especially when physical vs. override display resolutions differ).
2. **Broken text input**: Native `adb shell input text` only emulates ASCII key events — Chinese, Japanese, Korean, emojis, spaces, and special punctuation are dropped or mangled by the shell.

`adb-agent-skill` solves both cleanly:

| Capability | Solution | Highlights |
| :--- | :--- | :--- |
| **Precise UI Clicking** | `uiautomator` layout tree + **Set-of-Mark (SoM)** numbered bounding boxes | LLM picks `[id]` instead of guessing coordinates; `100%` center-point accuracy |
| **Non-Native UI Fallback** | Normalized coordinates (`0..1000`) + **Grid Crop Zoom** (`crop`) | For WebViews, Flutter, Canvas, and games without accessibility nodes |
| **UTF-8 / Chinese Typing** | Bundled **`scrcpy-server` v3.1** control channel (`SET_CLIPBOARD` + `paste=True`) | Zero APK installation, preserves your phone's active IME, handles CJK & Emoji |
| **Fallback Typing** | Optional `ADBKeyboard` Base64 broadcast & escaped ASCII `input` | Automatic fallback when an app blocks clipboard paste |

## Requirements

- **Python**: 3.10+
- **ADB**: Android Platform Tools (`adb` in `PATH`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `ADB_PATH`, or `--adb`)
- **Python dependency**: `Pillow >= 10.0.0` (only required for rendering SoM / crop images; text typing, key events, and semantic tapping work with Python stdlib alone)
- **Target device**: Android phone or emulator with **USB Debugging** enabled

## Quick Start

### 1. Install

Clone into your agent's global or project skills directory (e.g. `~/.agents/skills/adb-agent-skill`):

```bash
git clone https://github.com/thriller1982/adb-agent-skill.git
cd adb-agent-skill
pip install -r requirements.txt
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
DEVICE: ABC123456789 (Android 15)
SCREEN: Physical size: 1260x2800 | Override size: 1080x2400
```

### 3. Typical Agent Workflow

```bash
# 1. Capture screenshot, dump UI tree, and draw numbered SoM boxes (som.png)
python scripts/adb_ctrl.py inspect

# 2. Tap element [12] precisely at its bounding-box center
python scripts/adb_ctrl.py tap-id 12

# 3. Type Chinese / UTF-8 / Emoji directly into the focused input box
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
| `doctor` | Check ADB, bundled `scrcpy-server`, Pillow, and device info | `python scripts/adb_ctrl.py doctor` |
| `inspect` | Screenshot + UI XML dump + SoM annotated `som.png` | `python scripts/adb_ctrl.py inspect` |
| `tap-id <id>` | Tap element `[id]` from last `inspect` | `python scripts/adb_ctrl.py tap-id 5` |
| `tap-match <query>` | Dump UI XML and tap element matching text/desc/id | `python scripts/adb_ctrl.py tap-match "Search"` |
| `tap <x> <y>` | Tap exact pixels (or `0..1000` with `--norm`) | `python scripts/adb_ctrl.py tap 500 300 --norm` |
| `swipe <x1> <y1> <x2> <y2>` | Swipe gesture (`--duration <ms>`, `--norm`) | `python scripts/adb_ctrl.py swipe 500 800 500 200 --norm` |
| `crop <x1> <y1> <x2> <y2>` | Crop region & overlay pixel coordinate grid (`--norm`) | `python scripts/adb_ctrl.py crop 0 0 1000 350 --norm` |
| `text <content>` | Type UTF-8 text (`--clear`, `--enter`, `--method`) | `python scripts/adb_ctrl.py text "测试输入" --clear` |
| `key <keycode>` | Send key event (`back`, `home`, `enter`, `del`, `paste`, ...) | `python scripts/adb_ctrl.py key back` |

## Environment Variables

- `ADB_PATH`: Custom path to `adb` / `adb.exe` (useful if you want to share the exact `adb.exe` used by QtScrcpy or an Android emulator to avoid `5037` daemon conflicts)
- `SCRCPY_SERVER_PATH`: Custom `scrcpy-server` binary path (protocol v3.1 compatible)
- `ANDROID_HOME` / `ANDROID_SDK_ROOT`: Standard Android SDK discovery fallback

## Known Limitations

- **Clipboard-protected fields**: Some banking/password inputs disable paste events; if `scrcpy` clipboard paste is blocked by the app, install [ADBKeyboard](https://github.com/senzhk/ADBKeyBoard) and pass `--method adbkeyboard`.
- **Dynamic animations**: `uiautomator dump` can occasionally fail on rapidly animating screens (such as live video); `inspect` retries with `--compressed`, and you can pass `--no-xml` with `crop` + `tap --norm` as pure visual fallback.

## License & Attribution

- Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
- Bundles unmodified `scrcpy-server` v3.1 from [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) (Apache-2.0) — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
