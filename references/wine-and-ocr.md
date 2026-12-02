# Wine / Winlator, Games & OCR Reference

Use this guide when `uiautomator dump` returns `0` elements (e.g. Winlator `XServerDisplayActivity`, SurfaceView games, Flutter/Canvas apps).

## 1. Fast Inspection (`--no-xml`, Auto-Grid, `crop`)

- Pass `--no-xml` on Winlator/games to skip pointless `uiautomator dump` retries:
  ```bash
  python scripts/adb_ctrl.py inspect --no-xml
  ```
- Whenever UI XML has `0` elements, `inspect` **automatically** keeps the semi-transparent pixel coordinate grid **ON** on `som.png` (even when RapidOCR finds text elements), so you can read both OCR `[id]` boxes and cursor/icon pixel offsets at a glance. Pass `--no-grid` to disable.
- For tiny icons (e.g. 16x16 toolbar buttons), crop and zoom with a fine grid before clicking:
  ```bash
  python scripts/adb_ctrl.py crop 0 0 1000 350 --norm
  ```

## 2. Winlator Trackpad Mode vs. Touchscreen Mode (`chain` Workflow)

- **Touchscreen mode**: Tapping `(x, y)` clicks directly at `(x, y)`. Use `tap-match "D:" --cached --double` or `double-tap x y`.
- **Relative Trackpad mode (Winlator default)**: Tapping `(x, y)` clicks at the **current Wine cursor position** without moving the cursor!
  1. Read the Wine cursor position and target pixel position from the grid on `som.png`.
  2. Bundle relative `swipe` + `double-tap` + re-`inspect` into **one `chain` call** (reuses a single `scrcpy` socket and takes only a few seconds):
     ```bash
     python scripts/adb_ctrl.py chain "swipe 1000 500 880 419" "wait 0.3" "double-tap 1000 500" "wait 2" "inspect --no-xml"
     ```

## 3. Fast Multi-Touch Interactions

All commands below use `ScrcpyControlSession` (`scrcpy-server` v3.1) for millisecond-accurate timing:

- **Double-click (`double-tap`)**: `adb shell input tap` takes ~300–800ms per call, exceeding Wine/Android double-click thresholds (`300–500ms`). Use `double-tap x y --interval 60`.
- **Two-finger right-click (`right-click` / `two-finger-tap`)**: Simulates simultaneous two-finger touch (`pointerId=0` + `pointerId=1`):
  ```bash
  python scripts/adb_ctrl.py right-click 500 500                    # auto-offsets 2nd finger (+80px inside screen)
  python scripts/adb_ctrl.py right-click 500 500 580 500 --mode hold-tap
  ```
- **Rapid multi-point tapping (`multi-tap`)**:
  ```bash
  python scripts/adb_ctrl.py multi-tap 100,200 300,400 --interval 60 --repeat 3
  ```
