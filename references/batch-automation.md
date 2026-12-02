# Batch Automation Guide (Python API)

When a task repeats across many items (scrolling lists, waiting on progress dialogs, processing folders/albums), driving individual CLI calls via LLM turns wastes hundreds of turns and risks stale coordinates. Do **reconnaissance once** (`inspect --xml-only`), then write a short Python script importing `scripts/adb_ctrl.py`.

## Importing `adb_ctrl`

```python
import sys, time
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))  # point to <skill>/scripts
import adb_ctrl

client = adb_ctrl.AdbClient(adb_ctrl.find_adb())
```

## Key Primitives

- **`client.dump_ui_tree(retries=2) -> ET.Element`**: Fast UI hierarchy dump without taking a screenshot (`screencap`), ideal for polling loops and scrolling searches.
- **`adb_ctrl.find_nodes(root, **filters) -> list[dict]`**: Semantic query returning `{text, desc, resource_id, class, bounds, center, clickable, editable, scrollable}`.
  - Filters: `text`, `text_contains`, `desc`, `desc_contains`, `resource_id`, `resource_id_suffix`, `class_name`, `clickable`, `y_range=(y_min, y_max)`.
  - Use `y_range` (e.g. `(500, 2150)`) to exclude top breadcrumbs/headers and bottom navigation bars when scrolling lists.
- **`client.tap(x, y)` / `client.swipe(x1, y1, x2, y2, duration_ms)` / `client.keyevent("back")`**: Direct single-step actions.
- **`adb_ctrl.ScrcpyControlSession(client)`**: Reuse **one** socket connection for high-speed `tap`, `double_tap`, `long_press`, `multi_tap`, `two_finger_tap`, and UTF-8 `set_clipboard(text, paste=True)` inside loops (eliminates per-step `app_process` startup overhead).
- **`client.keep_awake_ping()`**: Periodically wake/touch status bar during long compression or transfer waits so the phone does not lock or exit privacy spaces.
- **`client.current_focus()`**: Check foreground window before critical clicks to verify the script has not drifted into another app or share sheet.

## Pattern: Scroll-and-Click + Poll Dialog

```python
def tap_list_item(label: str, max_scrolls: int = 10) -> bool:
    for _ in range(max_scrolls):
        root = client.dump_ui_tree()
        hits = adb_ctrl.find_nodes(root, text=label, y_range=(500, 2150))
        if hits:
            cx, cy = hits[0]["center"]
            client.tap(cx, cy)
            return True
        client.swipe(540, 1600, 540, 1000, 300)
        time.sleep(0.4)
    return False

def wait_until_gone(dialog_id_suffix: str, timeout: int = 300) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root = client.dump_ui_tree()
        if not adb_ctrl.find_nodes(root, resource_id_suffix=dialog_id_suffix):
            return
        client.keep_awake_ping()
        time.sleep(3.0)
    raise TimeoutError(f"Timed out waiting for {dialog_id_suffix}")
```

## Multi-User / Privacy Space Tip

- Check `adb shell pm list users` when files seen in an app are missing from `/sdcard`.
- Unrooted `adb` (`User 0`) cannot `adb pull` from isolated spaces like `User 666` (`Permission denied` / `No such file`), whereas `User 999` (App Twin) is often readable under `/storage/emulated/999/` depending on device ROM.
- When `User 666` blocks direct pulls, automate the privacy space's File Manager to archive/move items to `User 0`, then `adb pull` and verify counts before cleaning up temporary archives.
