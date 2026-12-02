# Wine / Winlator, Games & OCR Reference

Use this guide when `uiautomator dump` returns `0` elements (e.g. Winlator `XServerDisplayActivity`, SurfaceView games, Flutter/Canvas apps).

## 1. Screen Inspection (`--grid`, OCR, `crop`)

- `inspect` automatically falls back to `RapidOCR` (if `requirements-ocr.txt` is installed) and overlays a semi-transparent pixel coordinate grid onto `som.png` whenever `0` elements are detected.
- Pass `--grid` to force the pixel ruler even when OCR finds some text (useful for locating unlabeled icons alongside text):
  ```bash
  python scripts/adb_ctrl.py inspect --grid
  ```
- For tiny icons (e.g. 16x16 toolbar buttons), crop and zoom with a fine grid before clicking:
  ```bash
  python scripts/adb_ctrl.py crop 0 0 1000 350 --norm
  ```

## 2. Fast Multi-Touch & Wine Interactions

All commands below use `ScrcpyControlSession` (`scrcpy-server` v3.1) for millisecond-accurate timing:

- **Double-click (`double-tap`)**: `adb shell input tap` takes ~300–800ms per call, exceeding Wine/Android double-click thresholds (`300–500ms`). Use:
  ```bash
  python scripts/adb_ctrl.py double-tap 300 72 --interval 60
  ```
- **Two-finger right-click (`right-click` / `two-finger-tap`)**: Simulates simultaneous two-finger touch (`pointerId=0` + `pointerId=1`):
  ```bash
  python scripts/adb_ctrl.py right-click 500 500                    # auto-offsets 2nd finger (+80px inside screen)
  python scripts/adb_ctrl.py right-click 500 500 580 500 --mode hold-tap
  ```
- **Rapid multi-point tapping (`multi-tap`)**:
  ```bash
  python scripts/adb_ctrl.py multi-tap 100,200 300,400 --interval 60 --repeat 3
  ```

## 3. Winlator Touchpad vs. Touchscreen Mode Gotcha

- In Winlator's **Relative Touchpad** mode, tapping `(x, y)` clicks at the **current Wine cursor position** rather than warping the cursor to `(x, y)`.
- Switch Winlator container input to **Touchscreen** mode for absolute `tap` / `double-tap` / `tap-id`, or `swipe` from the current cursor position to move the pointer first.
