"""ADB Agent Skill Controller:
1. Precise UI clicking via UIAutomator XML tree, optional offline OCR, Set-of-Mark (SoM)
   annotated screenshots, whole-screen semi-transparent pixel grid, and grid crop zoom.
2. Fast scrcpy-server 3.1 touch & text injection (zero APK install):
   - UTF-8 / Chinese / Emoji typing without switching mobile IMEs
   - Sub-60ms double-tap, long-press, multi-point rapid tapping, and two-finger right-click.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

BUNDLED_SCRCPY_SERVER = Path(__file__).resolve().parent.parent / "assets" / "scrcpy-server"
STATE_DIR = Path(tempfile.gettempdir()) / "adb_agent_skill"
BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
DISPLAY_REAL_RE = re.compile(r"mOverrideDisplayInfo=DisplayInfo\{.*?real\s+(\d+)\s+x\s+(\d+)")
BASE_REAL_RE = re.compile(r"mBaseDisplayInfo=DisplayInfo\{.*?real\s+(\d+)\s+x\s+(\d+)")
FOCUS_WIN_RE = re.compile(r"mCurrentFocus=Window\{[0-9a-fA-F]+\s+u\d+\s+([^\s\}]+)")
FOCUSED_APP_RE = re.compile(r"mFocusedApp=ActivityRecord\{[0-9a-fA-F]+\s+u\d+\s+([^\s\}]+)")

SHARE_SHEET_MARKERS = ("chooseractivity", "resolveractivity", "intentresolver", "sharesheet")
HIGH_RISK_TEXT_KEYWORDS = (
    "分享", "转发", "朋友圈", "qq", "微信", "wechat", "weibo", "微博",
    "发送", "发表", "发布", "支付", "付款", "转账", "下单", "购买",
    "删除", "卸载", "注销", "格式化", "重置",
    "share", "send", "checkout", "delete", "uninstall",
)
HIGH_RISK_ID_RE = re.compile(r"(?:^|[_\W])(share|send|pay|delete|qq|wechat)(?:$|[_\W])")

KEY_ALIASES: dict[str, int] = {
    "home": 3,
    "back": 4,
    "call": 5,
    "endcall": 6,
    "up": 19,
    "down": 20,
    "left": 21,
    "right": 22,
    "center": 23,
    "vol_up": 24,
    "vol_down": 25,
    "power": 26,
    "camera": 27,
    "clear": 28,
    "tab": 61,
    "space": 62,
    "enter": 66,
    "del": 67,
    "backspace": 67,
    "menu": 82,
    "search": 84,
    "move_home": 122,
    "move_end": 123,
    "recents": 187,
    "app_switch": 187,
    "cut": 277,
    "copy": 278,
    "paste": 279,
}

SOM_PALETTE = [
    (220, 38, 38),    # red
    (37, 99, 235),    # blue
    (22, 163, 74),    # green
    (217, 119, 6),    # amber
    (147, 51, 234),   # purple
    (13, 148, 136),   # teal
    (219, 39, 119),   # pink
]


def find_adb(explicit: str | None = None) -> str:
    """Locate adb executable via CLI flag, env vars, PATH, or standard SDK locations."""
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise FileNotFoundError(f"ADB not found at: {explicit}")

    env_adb = os.environ.get("ADB_PATH")
    if env_adb and Path(env_adb).is_file():
        return env_adb

    which_adb = shutil.which("adb")
    if which_adb:
        return which_adb

    adb_name = "adb.exe" if os.name == "nt" else "adb"
    candidates: list[Path] = []
    for sdk_env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk_dir = os.environ.get(sdk_env)
        if sdk_dir:
            candidates.append(Path(sdk_dir) / "platform-tools" / adb_name)

    home = Path.home()
    if os.name == "nt":
        candidates.append(home / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    elif sys.platform == "darwin":
        candidates.extend([
            home / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
            Path("/opt/homebrew/bin/adb"),
            Path("/usr/local/bin/adb"),
        ])
    else:
        candidates.extend([
            home / "Android" / "Sdk" / "platform-tools" / "adb",
            Path("/usr/local/bin/adb"),
            Path("/usr/bin/adb"),
        ])

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "Could not locate adb. Install Android Platform Tools and add it to PATH, "
        "set ADB_PATH / ANDROID_HOME, or pass --adb <path>."
    )


def find_scrcpy_server(adb_path: str, explicit: str | None = None) -> str:
    """Locate scrcpy-server binary via CLI flag, env var, bundled asset, or adb sibling."""
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise FileNotFoundError(f"scrcpy-server not found at: {explicit}")

    env_srv = os.environ.get("SCRCPY_SERVER_PATH")
    if env_srv and Path(env_srv).is_file():
        return env_srv

    if BUNDLED_SCRCPY_SERVER.is_file():
        return str(BUNDLED_SCRCPY_SERVER)

    sibling = Path(adb_path).parent / "scrcpy-server"
    if sibling.is_file():
        return str(sibling)

    which_srv = shutil.which("scrcpy-server")
    if which_srv:
        return which_srv

    raise FileNotFoundError(
        "Could not locate scrcpy-server. Expected bundled assets/scrcpy-server or SCRCPY_SERVER_PATH."
    )


def _require_pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
        return Image, ImageDraw, ImageFont
    except ImportError as exc:
        req = Path(__file__).resolve().parent.parent / "requirements.txt"
        raise RuntimeError(
            f'Pillow is required for SoM/grid/crop rendering. Install via: pip install -r "{req}"'
        ) from exc


def _try_load_ocr():
    """Return ('v1'|'v2', RapidOCR_instance) or None if no OCR package is installed."""
    try:
        from rapidocr_onnxruntime import RapidOCR
        return ("v1", RapidOCR())
    except ImportError:
        pass
    try:
        from rapidocr import RapidOCR
        return ("v2", RapidOCR())
    except ImportError:
        return None


def _png_size(png_path: Path) -> tuple[int, int]:
    with png_path.open("rb") as f:
        header = f.read(24)
    if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
        return struct.unpack(">II", header[16:24])
    Image, _, _ = _require_pil()
    with Image.open(png_path) as im:
        return im.size


class AdbClient:
    def __init__(self, adb_path: str, serial: str | None = None):
        self.adb = adb_path
        self._ensure_server()
        self.serial = serial or self._detect_device()

    def _base_cmd(self) -> list[str]:
        cmd = [self.adb]
        if self.serial:
            cmd.extend(["-s", self.serial])
        return cmd

    def _ensure_server(self) -> None:
        subprocess.run(
            [self.adb, "start-server"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )

    def _detect_device(self) -> str:
        res = subprocess.run(
            [self.adb, "devices"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        devices = []
        for line in res.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        if not devices:
            raise RuntimeError("No connected ADB device found (status='device').")
        return devices[0]

    def run(self, *args: str, text: bool = True, check: bool = True, timeout: int = 20) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*self._base_cmd(), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=text,
            encoding="utf-8" if text else None,
            errors="replace" if text else None,
            check=check,
            timeout=timeout,
        )

    def shell(self, *args: str, text: bool = True, check: bool = True, timeout: int = 20) -> str:
        res = self.run("shell", *args, text=text, check=check, timeout=timeout)
        return res.stdout.strip() if text else ""

    def screen_size(self) -> tuple[int, int]:
        """Fast lookup of active display width x height (accounts for rotation & wm override)."""
        out = self.shell("dumpsys", "display", check=False, timeout=10)
        m = DISPLAY_REAL_RE.search(out) or BASE_REAL_RE.search(out)
        if m:
            return int(m.group(1)), int(m.group(2))
        raw_path, _, _, _ = _state_paths(self.serial)
        return self.screencap(raw_path)

    def current_focus(self) -> str:
        """Return foreground window/activity identifier (e.g. 'com.pkg/.Activity')."""
        out = self.shell("dumpsys", "window", check=False, timeout=8)
        matches = [m for m in FOCUS_WIN_RE.findall(out) if m and m != "null"]
        if matches:
            return matches[-1]
        app_matches = [m for m in FOCUSED_APP_RE.findall(out) if m and m != "null"]
        return app_matches[-1] if app_matches else ""

    def screencap(self, out_path: Path) -> tuple[int, int]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        res = self.run("exec-out", "screencap", "-p", text=False, timeout=20)
        out_path.write_bytes(res.stdout)
        return _png_size(out_path)

    def dump_ui_xml(self, out_path: Path, retries: int = 2) -> Path:
        remote = "/data/local/tmp/adb_agent_ui.xml"
        last_err = ""
        for attempt in range(retries + 1):
            flags = ["--compressed"] if attempt > 0 else []
            res = self.run("shell", "uiautomator", "dump", *flags, remote, check=False, timeout=20)
            combined = (res.stdout or "") + (res.stderr or "")
            if res.returncode == 0 and "UI hierchary dumped to" in combined:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                self.run("pull", remote, str(out_path), timeout=15)
                return out_path
            last_err = combined.strip()
            time.sleep(0.4)
        raise RuntimeError(f"uiautomator dump failed: {last_err}")

    def dump_ui_tree(self, retries: int = 2) -> ET.Element:
        """Dump UI XML and return parsed ElementTree root without taking a screenshot."""
        _, _, xml_path, _ = _state_paths(self.serial)
        self.dump_ui_xml(xml_path, retries=retries)
        return ET.parse(xml_path).getroot()

    def keep_awake_ping(self, x: int = 540, y: int = 20) -> None:
        """Send a benign status-bar tap + wakeup key to prevent screen timeout during long batches."""
        self.keyevent(224)
        self.tap(x, y)

    def tap(self, x: int, y: int) -> None:
        self.shell("input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.shell("input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))

    def keyevent(self, key: str | int) -> None:
        code = KEY_ALIASES.get(str(key).lower(), key)
        self.shell("input", "keyevent", str(code))


def _load_font(size: int):
    _, _, ImageFont = _require_pil()
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def parse_bounds(bounds_str: str) -> tuple[int, int, int, int] | None:
    m = BOUNDS_RE.match(bounds_str or "")
    if not m:
        return None
    x1, y1, x2, y2 = map(int, m.groups())
    return x1, y1, x2, y2


def find_nodes(
    root_or_xml: ET.Element | Path | str,
    *,
    text: str | None = None,
    text_contains: str | None = None,
    desc: str | None = None,
    desc_contains: str | None = None,
    resource_id: str | None = None,
    resource_id_suffix: str | None = None,
    class_name: str | None = None,
    clickable: bool | None = None,
    y_range: tuple[int, int] | None = None,
) -> list[dict[str, Any]]:
    """Query UI XML nodes semantically for batch Python scripts."""
    if isinstance(root_or_xml, (Path, str)):
        root = ET.parse(root_or_xml).getroot()
    else:
        root = root_or_xml

    results: list[dict[str, Any]] = []
    for node in root.iter("node"):
        a = node.attrib
        b = parse_bounds(a.get("bounds", ""))
        if not b:
            continue
        x1, y1, x2, y2 = b
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if y_range is not None and not (y_range[0] <= cy <= y_range[1]):
            continue

        n_text = (a.get("text") or "").strip()
        n_desc = (a.get("content-desc") or "").strip()
        n_rid = (a.get("resource-id") or "").strip()
        n_cls = (a.get("class") or "").split(".")[-1]
        n_click = a.get("clickable") == "true"

        if text is not None and n_text != text:
            continue
        if text_contains is not None and text_contains not in n_text:
            continue
        if desc is not None and n_desc != desc:
            continue
        if desc_contains is not None and desc_contains not in n_desc:
            continue
        if resource_id is not None and n_rid != resource_id:
            continue
        if resource_id_suffix is not None and not n_rid.endswith(resource_id_suffix):
            continue
        if class_name is not None and n_cls != class_name:
            continue
        if clickable is not None and n_click != clickable:
            continue

        results.append({
            "text": n_text,
            "desc": n_desc,
            "resource_id": n_rid,
            "class": n_cls,
            "bounds": [x1, y1, x2, y2],
            "center": [cx, cy],
            "clickable": n_click,
            "editable": "EditText" in n_cls,
            "scrollable": a.get("scrollable") == "true",
        })
    return results


def parse_ui_elements(xml_path: Path, screen_w: int, screen_h: int) -> list[dict[str, Any]]:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    screen_area = max(1, screen_w * screen_h)
    raw_items: list[dict[str, Any]] = []

    for node in root.iter("node"):
        a = node.attrib
        bounds_str = a.get("bounds", "")
        m = BOUNDS_RE.match(bounds_str)
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        w, h = x2 - x1, y2 - y1
        if w <= 2 or h <= 2:
            continue

        text = (a.get("text") or "").strip()
        desc = (a.get("content-desc") or "").strip()
        res_id = (a.get("resource-id") or "").strip()
        cls = (a.get("class") or "").split(".")[-1]
        clickable = a.get("clickable") == "true"
        long_clickable = a.get("long-clickable") == "true"
        checkable = a.get("checkable") == "true"
        scrollable = a.get("scrollable") == "true"
        editable = "EditText" in cls or (a.get("focusable") == "true" and "Text" in cls)

        area_ratio = (w * h) / screen_area
        if area_ratio >= 0.90 and not (text or desc or editable):
            continue

        if not (clickable or long_clickable or checkable or editable or text or desc):
            continue

        raw_items.append({
            "source": "ui",
            "bounds": [x1, y1, x2, y2],
            "center": [(x1 + x2) // 2, (y1 + y2) // 2],
            "class": cls,
            "text": text,
            "desc": desc,
            "resource_id": res_id.split("/")[-1] if "/" in res_id else res_id,
            "clickable": clickable,
            "editable": editable,
            "scrollable": scrollable,
        })

    by_bounds: dict[tuple[int, int, int, int], dict[str, Any]] = {}
    for item in raw_items:
        key = tuple(item["bounds"])
        prev = by_bounds.get(key)
        score = (
            (4 if item["editable"] else 0)
            + (3 if item["text"] else 0)
            + (2 if item["desc"] else 0)
            + (1 if item["clickable"] else 0)
        )
        if prev is None or score > prev["_score"]:
            item["_score"] = score
            by_bounds[key] = item

    elements = []
    for idx, item in enumerate(by_bounds.values(), start=1):
        item.pop("_score", None)
        item["id"] = idx
        elements.append(item)
    return elements


def detect_ocr_elements(image_path: Path, start_id: int = 1, min_score: float = 0.45) -> list[dict[str, Any]]:
    """Run local RapidOCR on screenshot and return standardized element dicts."""
    loaded = _try_load_ocr()
    if loaded is None:
        req = Path(__file__).resolve().parent.parent / "requirements-ocr.txt"
        raise RuntimeError(
            f'RapidOCR is not installed. Install optional OCR support via: pip install -r "{req}"'
        )
    api_ver, engine = loaded
    elements: list[dict[str, Any]] = []

    if api_ver == "v1":
        res, _ = engine(str(image_path))
        rows = [(box, txt, float(sc)) for box, txt, sc in (res or [])]
    else:
        out = engine(str(image_path))
        boxes = getattr(out, "boxes", None) or []
        txts = getattr(out, "txts", None) or []
        scores = getattr(out, "scores", None) or []
        rows = [(b, t, float(s)) for b, t, s in zip(boxes, txts, scores)]

    idx = start_id
    for box, txt, score in rows:
        txt = (txt or "").strip()
        if not txt or score < min_score:
            continue
        xs = [int(round(p[0])) for p in box]
        ys = [int(round(p[1])) for p in box]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
        if x2 <= x1 or y2 <= y1:
            continue
        elements.append({
            "id": idx,
            "source": "ocr",
            "bounds": [x1, y1, x2, y2],
            "center": [(x1 + x2) // 2, (y1 + y2) // 2],
            "class": f"OCR({score:.2f})",
            "text": txt,
            "desc": "",
            "resource_id": "",
            "clickable": True,
            "editable": False,
            "scrollable": False,
        })
        idx += 1
    return elements


def draw_coordinate_grid(base_im, major_step: int = 200, minor_step: int = 100):
    """Overlay a semi-transparent pixel coordinate grid onto an Image without altering raw.png."""
    Image, ImageDraw, _ = _require_pil()
    rgba = base_im.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _load_font(15)
    w, h = rgba.size

    for x in range(minor_step, w, minor_step):
        is_major = (x % major_step == 0)
        color = (255, 60, 60, 120) if is_major else (0, 210, 255, 55)
        draw.line([(x, 0), (x, h)], fill=color, width=2 if is_major else 1)
        if is_major:
            label = str(x)
            tb = draw.textbbox((0, 0), label, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            lx = min(w - tw - 8, x + 3)
            for ly in (3, max(3, h - th - 9)):
                draw.rectangle([lx, ly, lx + tw + 6, ly + th + 6], fill=(0, 0, 0, 175))
                draw.text((lx + 3, ly + 3 - tb[1]), label, fill=(255, 255, 0, 240), font=font)

    for y in range(minor_step, h, minor_step):
        is_major = (y % major_step == 0)
        color = (255, 60, 60, 120) if is_major else (0, 210, 255, 55)
        draw.line([(0, y), (w, y)], fill=color, width=2 if is_major else 1)
        if is_major:
            label = str(y)
            tb = draw.textbbox((0, 0), label, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            ly = min(h - th - 8, y + 3)
            for lx in (3, max(3, w - tw - 9)):
                draw.rectangle([lx, ly, lx + tw + 6, ly + th + 6], fill=(0, 0, 0, 175))
                draw.text((lx + 3, ly + 3 - tb[1]), label, fill=(255, 255, 0, 240), font=font)

    return Image.alpha_composite(rgba, overlay).convert("RGB")


def render_som_image(raw_path: Path, som_path: Path, elements: list[dict[str, Any]], with_grid: bool = False) -> None:
    Image, ImageDraw, _ = _require_pil()
    with Image.open(raw_path).convert("RGB") as opened:
        im = draw_coordinate_grid(opened) if with_grid else opened.copy()
        draw = ImageDraw.Draw(im)
        font = _load_font(20)
        for el in elements:
            idx = el["id"]
            x1, y1, x2, y2 = el["bounds"]
            color = SOM_PALETTE[(idx - 1) % len(SOM_PALETTE)]
            draw.rectangle([x1, y1, x2, y2], outline=color, width=3)

            label = str(idx)
            tb = draw.textbbox((0, 0), label, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            pad = 4
            bx1 = max(0, min(im.width - tw - pad * 2, x1))
            by1 = y1 - th - pad * 2 if y1 >= th + pad * 2 else y1
            bx2 = bx1 + tw + pad * 2
            by2 = by1 + th + pad * 2
            draw.rectangle([bx1, by1, bx2, by2], fill=color)
            draw.text((bx1 + pad, by1 + pad - tb[1]), label, fill=(255, 255, 255), font=font)
        som_path.parent.mkdir(parents=True, exist_ok=True)
        im.save(som_path)


def render_grid_crop(raw_path: Path, crop_path: Path, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    Image, ImageDraw, _ = _require_pil()
    with Image.open(raw_path).convert("RGB") as im:
        x1 = max(0, min(im.width - 1, box[0]))
        y1 = max(0, min(im.height - 1, box[1]))
        x2 = max(x1 + 1, min(im.width, box[2]))
        y2 = max(y1 + 1, min(im.height, box[3]))
        cropped = im.crop((x1, y1, x2, y2))

        scale = 2 if max(cropped.size) < 700 else 1
        if scale > 1:
            cropped = cropped.resize((cropped.width * scale, cropped.height * scale), Image.Resampling.NEAREST)

        draw = ImageDraw.Draw(cropped)
        font = _load_font(16)
        cw, ch = cropped.size
        steps = 5
        for i in range(1, steps):
            gx = int(cw * i / steps)
            gy = int(ch * i / steps)
            real_x = x1 + int((x2 - x1) * i / steps)
            real_y = y1 + int((y2 - y1) * i / steps)
            draw.line([(gx, 0), (gx, ch)], fill=(255, 64, 64), width=1)
            draw.line([(0, gy), (cw, gy)], fill=(255, 64, 64), width=1)
            draw.rectangle([gx + 2, 2, gx + 54, 22], fill=(0, 0, 0))
            draw.text((gx + 4, 3), str(real_x), fill=(255, 255, 0), font=font)
            draw.rectangle([2, gy + 2, 54, gy + 22], fill=(0, 0, 0))
            draw.text((4, gy + 3), str(real_y), fill=(255, 255, 0), font=font)

        crop_path.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(crop_path)
        return (x1, y1, x2, y2)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(f"Socket closed while reading ({len(buf)}/{n} bytes).")
        buf.extend(chunk)
    return bytes(buf)


def _ensure_scrcpy_jar(client: AdbClient, server_path: str) -> str:
    remote_jar = "/data/local/tmp/scrcpy-server.jar"
    local_size = Path(server_path).stat().st_size
    remote_size = client.shell("stat", "-c", "%s", remote_jar, check=False)
    if remote_size != str(local_size):
        client.run("push", server_path, remote_jar, timeout=20)
    return remote_jar


class ScrcpyControlSession:
    """Short-lived scrcpy-server 3.1 control socket for low-latency touch & clipboard actions."""

    ACTION_DOWN = 0
    ACTION_UP = 1
    ACTION_MOVE = 2

    def __init__(self, client: AdbClient, server_path: str | None = None):
        self.client = client
        self.server_path = find_scrcpy_server(client.adb, server_path)
        self.proc: subprocess.Popen | None = None
        self.local_port: str | None = None
        self.sock: socket.socket | None = None
        self._seq = 1

    def __enter__(self) -> ScrcpyControlSession:
        remote_jar = _ensure_scrcpy_jar(self.client, self.server_path)
        scid = f"{secrets.randbelow(0x7FFFFFFF):08x}"
        cmd = [
            *self.client._base_cmd(),
            "shell",
            (
                f"CLASSPATH={remote_jar} app_process / com.genymobile.scrcpy.Server 3.1 "
                f"scid={scid} tunnel_forward=true video=false audio=false control=true "
                f"cleanup=false log_level=error"
            ),
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        ready = False
        for _ in range(40):
            if self.proc.poll() is not None:
                out = self.proc.stdout.read().decode(errors="replace") if self.proc.stdout else ""
                raise RuntimeError(f"scrcpy-server exited prematurely: {out}")
            unix_out = self.client.shell("grep", f"scrcpy_{scid}", "/proc/net/unix", check=False)
            if scid in unix_out:
                ready = True
                break
            time.sleep(0.08)
        if not ready:
            raise TimeoutError("Timed out waiting for scrcpy-server socket.")

        fwd = self.client.run("forward", "tcp:0", f"localabstract:scrcpy_{scid}")
        self.local_port = fwd.stdout.strip()
        self.sock = socket.create_connection(("127.0.0.1", int(self.local_port)), timeout=5)
        self.sock.settimeout(3.0)
        # scrcpy 3.1 handshake: 1-byte dummy + 64-byte device name
        _recv_exact(self.sock, 65)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        if self.local_port:
            self.client.run("forward", "--remove", f"tcp:{self.local_port}", check=False)
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            if self.proc.stdout is not None:
                try:
                    self.proc.stdout.close()
                except OSError:
                    pass

    def set_clipboard(self, text: str, paste: bool = True) -> None:
        assert self.sock is not None
        seq = self._seq
        self._seq += 1
        payload = text.encode("utf-8")
        msg = struct.pack("!BQ?I", 9, seq, paste, len(payload)) + payload
        self.sock.sendall(msg)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            msg_type = _recv_exact(self.sock, 1)[0]
            if msg_type == 1:
                ack_seq = struct.unpack("!Q", _recv_exact(self.sock, 8))[0]
                if ack_seq == seq:
                    break
            elif msg_type == 0:
                clip_len = struct.unpack("!I", _recv_exact(self.sock, 4))[0]
                if clip_len > 0:
                    _recv_exact(self.sock, clip_len)
            elif msg_type == 2:
                _, data_len = struct.unpack("!HH", _recv_exact(self.sock, 4))
                if data_len > 0:
                    _recv_exact(self.sock, data_len)
            else:
                break
        time.sleep(0.15)

    def inject_touch(
        self,
        action: int,
        pointer_id: int,
        x: int,
        y: int,
        width: int,
        height: int,
        pressure: int | None = None,
    ) -> None:
        assert self.sock is not None
        cx = max(0, min(width - 1, int(x)))
        cy = max(0, min(height - 1, int(y)))
        if pressure is None:
            pressure = 0 if action == self.ACTION_UP else 0xFFFF
        pkt = struct.pack("!BBqiiHHHII", 2, action, pointer_id, cx, cy, width, height, pressure, 0, 0)
        self.sock.sendall(pkt)

    def tap(self, x: int, y: int, width: int, height: int, hold_ms: int = 30) -> None:
        self.inject_touch(self.ACTION_DOWN, 0, x, y, width, height)
        time.sleep(max(0.01, hold_ms / 1000.0))
        self.inject_touch(self.ACTION_UP, 0, x, y, width, height)

    def double_tap(self, x: int, y: int, width: int, height: int, interval_ms: int = 60, hold_ms: int = 25) -> None:
        self.tap(x, y, width, height, hold_ms=hold_ms)
        time.sleep(max(0.01, interval_ms / 1000.0))
        self.tap(x, y, width, height, hold_ms=hold_ms)

    def long_press(self, x: int, y: int, width: int, height: int, duration_ms: int = 650) -> None:
        self.inject_touch(self.ACTION_DOWN, 0, x, y, width, height)
        time.sleep(max(0.1, duration_ms / 1000.0))
        self.inject_touch(self.ACTION_UP, 0, x, y, width, height)

    def swipe(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        width: int,
        height: int,
        duration_ms: int = 300,
        steps: int = 12,
    ) -> None:
        steps = max(2, steps)
        dt = max(0.005, (duration_ms / 1000.0) / steps)
        self.inject_touch(self.ACTION_DOWN, 0, x1, y1, width, height)
        for i in range(1, steps + 1):
            t = i / steps
            ix = round(x1 + (x2 - x1) * t)
            iy = round(y1 + (y2 - y1) * t)
            time.sleep(dt)
            self.inject_touch(self.ACTION_MOVE, 0, ix, iy, width, height)
        self.inject_touch(self.ACTION_UP, 0, x2, y2, width, height)

    def multi_tap(
        self,
        points: list[tuple[int, int]],
        width: int,
        height: int,
        interval_ms: int = 60,
        repeat: int = 1,
        hold_ms: int = 25,
    ) -> None:
        total = len(points) * repeat
        done = 0
        for _ in range(repeat):
            for px, py in points:
                self.tap(px, py, width, height, hold_ms=hold_ms)
                done += 1
                if done < total:
                    time.sleep(max(0.01, interval_ms / 1000.0))

    def two_finger_tap(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        width: int,
        height: int,
        hold_ms: int = 70,
        mode: str = "simultaneous",
    ) -> None:
        if mode == "hold-tap":
            self.inject_touch(self.ACTION_DOWN, 0, x1, y1, width, height)
            time.sleep(0.04)
            self.inject_touch(self.ACTION_DOWN, 1, x2, y2, width, height)
            time.sleep(max(0.02, hold_ms / 1000.0))
            self.inject_touch(self.ACTION_UP, 1, x2, y2, width, height)
            time.sleep(0.03)
            self.inject_touch(self.ACTION_UP, 0, x1, y1, width, height)
        else:
            self.inject_touch(self.ACTION_DOWN, 0, x1, y1, width, height)
            self.inject_touch(self.ACTION_DOWN, 1, x2, y2, width, height)
            time.sleep(max(0.02, hold_ms / 1000.0))
            self.inject_touch(self.ACTION_UP, 1, x2, y2, width, height)
            self.inject_touch(self.ACTION_UP, 0, x1, y1, width, height)
        time.sleep(0.08)


def inject_text_scrcpy(client: AdbClient, text: str, paste: bool = True, server_path: str | None = None) -> None:
    with ScrcpyControlSession(client, server_path) as ctrl:
        ctrl.set_clipboard(text, paste=paste)


def inject_text_adbkeyboard(client: AdbClient, text: str) -> bool:
    imes = client.shell("ime", "list", "-s", check=False).splitlines()
    adb_ime = "com.android.adbkeyboard/.AdbIME"
    if adb_ime not in imes:
        return False
    prev_ime = client.shell("settings", "get", "secure", "default_input_method", check=False)
    try:
        client.shell("ime", "enable", adb_ime, check=False)
        client.shell("ime", "set", adb_ime)
        time.sleep(0.2)
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        client.shell("am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64)
        time.sleep(0.15)
        return True
    finally:
        if prev_ime and prev_ime != adb_ime:
            client.shell("ime", "set", prev_ime, check=False)


def inject_text_ascii_input(client: AdbClient, text: str) -> None:
    if not text.isascii():
        raise ValueError("`adb shell input text` only supports ASCII.")
    escaped = (
        text.replace("\\", "\\\\")
        .replace(" ", "%s")
        .replace('"', '\\"')
        .replace("'", "\\'")
        .replace("&", "\\&")
        .replace("<", "\\<")
        .replace(">", "\\>")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("|", "\\|")
        .replace(";", "\\;")
    )
    client.shell("input", "text", escaped)


def clear_focused_input(client: AdbClient) -> None:
    res = client.run("shell", "input", "keycombination", "113", "29", check=False)
    if res.returncode == 0:
        client.keyevent("del")
    else:
        client.keyevent("move_end")
        for _ in range(20):
            client.keyevent("del")


def _state_paths(serial: str) -> tuple[Path, Path, Path, Path]:
    safe_serial = re.sub(r"[^A-Za-z0-9_.-]", "_", serial)
    base = STATE_DIR / safe_serial
    return base / "raw.png", base / "som.png", base / "ui.xml", base / "state.json"


def _load_state(serial: str) -> dict[str, Any]:
    _, _, _, state_path = _state_paths(serial)
    if not state_path.is_file():
        raise FileNotFoundError("No saved UI state yet. Run `inspect` first.")
    return json.loads(state_path.read_text(encoding="utf-8"))


def _resolve_point(client: AdbClient, x: float, y: float, norm: bool, screen: tuple[int, int] | None = None) -> tuple[int, int, int, int]:
    w, h = screen or client.screen_size()
    if norm:
        return round(x / 1000.0 * w), round(y / 1000.0 * h), w, h
    return round(x), round(y), w, h


def _auto_second_finger(x: int, y: int, w: int, h: int, offset: int = 80) -> tuple[int, int]:
    """Pick a safe second-finger point inside screen bounds, avoiding edge-gesture zones."""
    margin = 48
    if x + offset <= w - margin:
        x2 = x + offset
    elif x - offset >= margin:
        x2 = x - offset
    else:
        x2 = max(margin, min(w - margin, x + (offset if x < w // 2 else -offset)))
    return x2, max(margin, min(h - margin, y))


def _is_sharesheet(focus: str) -> bool:
    low = focus.lower()
    return any(marker in low for marker in SHARE_SHEET_MARKERS)


def _element_risk_hits(el: dict[str, Any]) -> list[str]:
    label_blob = f"{el.get('text', '')} {el.get('desc', '')}".lower()
    hits = [kw for kw in HIGH_RISK_TEXT_KEYWORDS if kw in label_blob]
    res_id = (el.get("resource_id") or "").lower()
    if res_id:
        for m in HIGH_RISK_ID_RE.findall(res_id):
            if m not in hits:
                hits.append(f"id:{m}")
    return hits


def _check_target_safety(
    client: AdbClient,
    target: dict[str, Any],
    saved_focus: str,
    strict: bool = False,
    force: bool = False,
    now_focus: str | None = None,
) -> None:
    if force:
        return
    focus = now_focus if now_focus is not None else client.current_focus()
    warnings: list[str] = []
    if focus and _is_sharesheet(focus):
        warnings.append(
            f"foreground is System ShareSheet ({focus!r}) — run 'key back' if unintended"
        )
    if saved_focus and focus and saved_focus != focus:
        warnings.append(
            f"foreground changed since last inspect ({saved_focus!r} -> {focus!r})"
        )
    hits = _element_risk_hits(target)
    if hits:
        warnings.append(
            f"high-risk target [{target.get('id', '?')}] (text={target.get('text')!r}, matched={hits})"
        )
    if not warnings:
        return
    msg = "; ".join(warnings)
    if strict:
        raise RuntimeError(f"Blocked by --strict safety guard: {msg}. Pass --force to override.")
    print(f"SAFETY_WARNING: {msg}", file=sys.stderr)


def _execute_point_action(
    client: AdbClient,
    x: int,
    y: int,
    w: int,
    h: int,
    args: argparse.Namespace,
    label: str = "",
) -> None:
    if getattr(args, "right", False):
        x2, y2 = _auto_second_finger(x, y, w, h)
        with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
            ctrl.two_finger_tap(x, y, x2, y2, w, h, hold_ms=args.hold, mode=args.right_mode)
        print(f"Two-finger right-click {label}at ({x}, {y}) + ({x2}, {y2}) [{args.right_mode}]")
    elif getattr(args, "double", False):
        with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
            ctrl.double_tap(x, y, w, h, interval_ms=args.interval, hold_ms=args.hold)
        print(f"Double-tapped {label}at ({x}, {y}) (interval={args.interval}ms)")
    elif getattr(args, "long_press", False):
        with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
            ctrl.long_press(x, y, w, h, duration_ms=args.duration)
        print(f"Long-pressed {label}at ({x}, {y}) ({args.duration}ms)")
    else:
        client.tap(x, y)
        print(f"Tapped {label}at ({x}, {y})")


def cmd_doctor(args: argparse.Namespace) -> None:
    adb_path = find_adb(args.adb)
    print(f"ADB: {adb_path}")
    try:
        srv_path = find_scrcpy_server(adb_path, args.scrcpy_server)
        print(f"SCRCPY_SERVER: {srv_path} ({Path(srv_path).stat().st_size} bytes)")
    except Exception as exc:
        print(f"SCRCPY_SERVER: MISSING ({exc})")

    try:
        _require_pil()
        print("PILLOW: OK")
    except Exception as exc:
        print(f"PILLOW: MISSING ({exc})")

    ocr_loaded = _try_load_ocr()
    if ocr_loaded:
        print(f"OCR: RapidOCR ({ocr_loaded[0]}) OK")
    else:
        req_ocr = Path(__file__).resolve().parent.parent / "requirements-ocr.txt"
        print(f'OCR: NOT_INSTALLED (optional, install via: pip install -r "{req_ocr}")')

    try:
        client = AdbClient(adb_path, args.serial)
        model = client.shell("getprop", "ro.product.model", check=False)
        android_ver = client.shell("getprop", "ro.build.version.release", check=False)
        wm_size = " | ".join(client.shell("wm", "size", check=False).splitlines())
        active_w, active_h = client.screen_size()
        imes = client.shell("ime", "list", "-s", check=False).splitlines()
        print(f"DEVICE: {client.serial} ({model}, Android {android_ver})")
        print(f"SCREEN: {wm_size} | Active: {active_w}x{active_h}")
        print(f"IMES: {', '.join(imes) if imes else 'none'}")
    except Exception as exc:
        print(f"DEVICE: NOT_CONNECTED ({exc})")


def cmd_inspect(client: AdbClient, args: argparse.Namespace) -> None:
    raw_path, som_path, xml_path, state_path = _state_paths(client.serial)
    focus = client.current_focus()
    if args.xml_only:
        w, h = client.screen_size()
    else:
        w, h = client.screencap(raw_path)

    elements: list[dict[str, Any]] = []
    xml_ok = True
    xml_err = ""
    if not args.no_xml:
        try:
            client.dump_ui_xml(xml_path)
            elements = parse_ui_elements(xml_path, w, h)
        except Exception as exc:
            xml_ok = False
            xml_err = str(exc)

    xml_count = len(elements)
    ocr_note = ""
    should_run_ocr = (not args.xml_only) and (args.ocr or (not args.no_ocr and xml_count == 0))
    if should_run_ocr:
        if _try_load_ocr() is not None:
            try:
                ocr_elems = detect_ocr_elements(raw_path, start_id=len(elements) + 1)
                elements.extend(ocr_elems)
                if ocr_elems:
                    ocr_note = f"OCR added {len(ocr_elems)} elements"
            except Exception as exc:
                ocr_note = f"OCR failed: {exc}"
        elif args.ocr:
            req_ocr = Path(__file__).resolve().parent.parent / "requirements-ocr.txt"
            raise RuntimeError(f'RapidOCR not installed. Run: pip install -r "{req_ocr}"')
        elif xml_count == 0:
            ocr_note = "No UI XML elements found; install rapidocr-onnxruntime for OCR fallback."

    # Keep pixel grid ON automatically on non-native screens (xml_count == 0), even when OCR finds text.
    use_grid = (not args.xml_only) and (not args.no_grid) and (args.grid or (xml_count == 0))
    som_warning = ""
    if not args.xml_only:
        try:
            render_som_image(raw_path, som_path, elements, with_grid=use_grid)
        except Exception as exc:
            som_warning = str(exc)
            shutil.copyfile(raw_path, som_path)

    state = {
        "serial": client.serial,
        "focus": focus,
        "width": w,
        "height": h,
        "raw_path": "" if args.xml_only else str(raw_path),
        "som_path": "" if args.xml_only else str(som_path),
        "elements": elements,
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"DEVICE: {client.serial}  SIZE: {w}x{h}  GRID: {'ON' if use_grid else 'OFF'}")
    print(f"FOCUS: {focus or 'unknown'}")
    if focus and _is_sharesheet(focus):
        print("FOCUS_WARNING: System ShareSheet/Chooser is active! Run 'key back' if unintended.")
    if not args.xml_only:
        print(f"RAW: {raw_path}")
        print(f"SOM: {som_path}")
    if not xml_ok:
        print(f"UI_XML_WARNING: {xml_err}")
    if ocr_note:
        print(f"OCR_INFO: {ocr_note}")
    if som_warning:
        print(f"SOM_WARNING: {som_warning}")
    print(f"ELEMENTS ({len(elements)}):")
    for el in elements:
        src_tag = "[OCR]" if el.get("source") == "ocr" else ""
        parts = [f"[{el['id']}]", f"{el['class']}{src_tag}"]
        if el["text"]:
            parts.append(f'text={json.dumps(el["text"], ensure_ascii=False)}')
        if el["desc"]:
            parts.append(f'desc={json.dumps(el["desc"], ensure_ascii=False)}')
        if el["resource_id"]:
            parts.append(f'id={el["resource_id"]}')
        flags = []
        if el["editable"]:
            flags.append("edit")
        if el["clickable"]:
            flags.append("click")
        if el["scrollable"]:
            flags.append("scroll")
        if flags:
            parts.append(f'({",".join(flags)})')
        if _element_risk_hits(el):
            parts.append("[WARN:high-risk]")
        parts.append(f"center=({el['center'][0]},{el['center'][1]})")
        parts.append(f"bounds={el['bounds']}")
        print(" ".join(parts))


def cmd_tap_id(client: AdbClient, args: argparse.Namespace) -> None:
    state = _load_state(client.serial)
    target = next((e for e in state["elements"] if e["id"] == args.element_id), None)
    if not target:
        raise ValueError(f"Element id [{args.element_id}] not found in last inspect state.")
    _check_target_safety(client, target, state.get("focus", ""), strict=args.strict, force=args.force)
    cx = target["center"][0] + args.offset_x
    cy = target["center"][1] + args.offset_y
    w, h = int(state["width"]), int(state["height"])
    label = f"[{args.element_id}] (text={target['text']!r}) "
    _execute_point_action(client, cx, cy, w, h, args, label=label)


def cmd_tap_match(client: AdbClient, args: argparse.Namespace) -> None:
    q = args.query
    if args.cached:
        state = _load_state(client.serial)
        focus = client.current_focus()
        w, h = int(state["width"]), int(state["height"])
        elements = state.get("elements", [])
        matches = [
            e for e in elements
            if (q in e.get("text", "")) or (q in e.get("desc", "")) or (q == e.get("resource_id", ""))
            or (e.get("source") == "ocr" and q.lower() in e.get("text", "").lower())
        ]
    else:
        raw_path, _, xml_path, _ = _state_paths(client.serial)
        focus = client.current_focus()
        w, h = client.screen_size()
        elements = []
        if not args.ocr:
            try:
                client.dump_ui_xml(xml_path)
                elements = parse_ui_elements(xml_path, w, h)
            except Exception:
                elements = []

        matches = [
            e for e in elements
            if (q in e["text"]) or (q in e["desc"]) or (q == e["resource_id"])
        ]
        if not matches and _try_load_ocr() is not None:
            w, h = client.screencap(raw_path)
            ocr_elems = detect_ocr_elements(raw_path, start_id=len(elements) + 1)
            matches = [e for e in ocr_elems if q.lower() in e["text"].lower()]

    if not matches:
        raise ValueError(f"No UI or OCR element matching {q!r} found.")
    idx = min(args.index, len(matches) - 1)
    target = matches[idx]
    _check_target_safety(client, target, focus, strict=args.strict, force=args.force, now_focus=focus)
    cx, cy = target["center"]
    label = f"match #{idx} for {q!r} "
    _execute_point_action(client, cx, cy, w, h, args, label=label)


def cmd_tap(client: AdbClient, args: argparse.Namespace) -> None:
    x, y, _, _ = _resolve_point(client, args.x, args.y, args.norm)
    client.tap(x, y)
    print(f"Tapped ({x}, {y})")


def cmd_double_tap(client: AdbClient, args: argparse.Namespace) -> None:
    x, y, w, h = _resolve_point(client, args.x, args.y, args.norm)
    with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
        ctrl.double_tap(x, y, w, h, interval_ms=args.interval, hold_ms=args.hold)
    print(f"Double-tapped ({x}, {y}) on {w}x{h} (interval={args.interval}ms)")


def cmd_long_press(client: AdbClient, args: argparse.Namespace) -> None:
    x, y, w, h = _resolve_point(client, args.x, args.y, args.norm)
    with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
        ctrl.long_press(x, y, w, h, duration_ms=args.duration)
    print(f"Long-pressed ({x}, {y}) on {w}x{h} ({args.duration}ms)")


def _parse_point_arg(token: str) -> tuple[float, float]:
    parts = token.split(",")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"Expected point as x,y, got: {token!r}")
    return float(parts[0]), float(parts[1])


def cmd_multi_tap(client: AdbClient, args: argparse.Namespace) -> None:
    w, h = client.screen_size()
    resolved: list[tuple[int, int]] = []
    for px, py in args.points:
        rx, ry, _, _ = _resolve_point(client, px, py, args.norm, screen=(w, h))
        resolved.append((rx, ry))
    with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
        ctrl.multi_tap(resolved, w, h, interval_ms=args.interval, repeat=args.repeat, hold_ms=args.hold)
    print(f"Multi-tapped {len(resolved)} point(s) x{args.repeat} (interval={args.interval}ms): {resolved}")


def cmd_right_click(client: AdbClient, args: argparse.Namespace) -> None:
    w, h = client.screen_size()
    x1, y1, _, _ = _resolve_point(client, args.x, args.y, args.norm, screen=(w, h))
    if args.x2 is not None and args.y2 is not None:
        x2, y2, _, _ = _resolve_point(client, args.x2, args.y2, args.norm, screen=(w, h))
    elif args.x2 is not None or args.y2 is not None:
        raise ValueError("Provide both x2 and y2, or omit both for automatic second-finger offset.")
    else:
        x2, y2 = _auto_second_finger(x1, y1, w, h, offset=args.offset)

    with ScrcpyControlSession(client, args.scrcpy_server) as ctrl:
        ctrl.two_finger_tap(x1, y1, x2, y2, w, h, hold_ms=args.hold, mode=args.mode)
    print(f"Two-finger right-click ({x1}, {y1}) + ({x2}, {y2}) on {w}x{h} [mode={args.mode}, hold={args.hold}ms]")


def cmd_swipe(client: AdbClient, args: argparse.Namespace) -> None:
    w, h = client.screen_size() if args.norm else (0, 0)
    if args.norm:
        x1 = round(args.x1 / 1000.0 * w)
        y1 = round(args.y1 / 1000.0 * h)
        x2 = round(args.x2 / 1000.0 * w)
        y2 = round(args.y2 / 1000.0 * h)
    else:
        x1, y1, x2, y2 = round(args.x1), round(args.y1), round(args.x2), round(args.y2)
    client.swipe(x1, y1, x2, y2, args.duration)
    print(f"Swiped ({x1}, {y1}) -> ({x2}, {y2}) in {args.duration}ms")


def cmd_crop(client: AdbClient, args: argparse.Namespace) -> None:
    raw_path, _, _, _ = _state_paths(client.serial)
    if not raw_path.is_file():
        client.screencap(raw_path)
    w, h = _png_size(raw_path)
    if args.norm:
        box = (
            round(args.x1 / 1000.0 * w),
            round(args.y1 / 1000.0 * h),
            round(args.x2 / 1000.0 * w),
            round(args.y2 / 1000.0 * h),
        )
    else:
        box = (round(args.x1), round(args.y1), round(args.x2), round(args.y2))
    crop_path = raw_path.parent / "crop.png"
    actual = render_grid_crop(raw_path, crop_path, box)
    print(f"CROP: {crop_path}  BOX_PX: {actual}")


def cmd_text(client: AdbClient, args: argparse.Namespace) -> None:
    if args.clear:
        clear_focused_input(client)
        time.sleep(0.15)

    method = args.method
    used = method
    if method == "auto":
        try:
            inject_text_scrcpy(client, args.content, paste=True, server_path=args.scrcpy_server)
            used = "scrcpy"
        except Exception as scrcpy_err:
            if inject_text_adbkeyboard(client, args.content):
                used = "adbkeyboard"
            elif args.content.isascii():
                inject_text_ascii_input(client, args.content)
                used = "input"
            else:
                raise RuntimeError(f"All text injection methods failed. scrcpy error: {scrcpy_err}") from scrcpy_err
    elif method == "scrcpy":
        inject_text_scrcpy(client, args.content, paste=True, server_path=args.scrcpy_server)
    elif method == "adbkeyboard":
        if not inject_text_adbkeyboard(client, args.content):
            raise RuntimeError("ADBKeyboard (com.android.adbkeyboard/.AdbIME) is not installed.")
    elif method == "input":
        inject_text_ascii_input(client, args.content)

    if args.enter:
        time.sleep(0.15)
        client.keyevent("enter")
    print(f"Typed {len(args.content)} chars via {used}: {args.content!r}")


def cmd_key(client: AdbClient, args: argparse.Namespace) -> None:
    client.keyevent(args.keycode)
    print(f"Sent keyevent: {args.keycode}")


def cmd_chain(client: AdbClient, args: argparse.Namespace) -> None:
    """Execute multiple actions in one process, reusing a single scrcpy control socket."""
    parser = build_parser()
    w, h = client.screen_size()
    ctrl_session: ScrcpyControlSession | None = None

    def get_ctrl() -> ScrcpyControlSession:
        nonlocal ctrl_session
        if ctrl_session is None:
            ctrl_session = ScrcpyControlSession(client, args.scrcpy_server)
            ctrl_session.__enter__()
        return ctrl_session

    def close_ctrl() -> None:
        nonlocal ctrl_session
        if ctrl_session is not None:
            ctrl_session.__exit__(None, None, None)
            ctrl_session = None

    try:
        for raw_step in args.steps:
            tokens = shlex.split(raw_step)
            if not tokens:
                continue
            verb = tokens[0].lower()
            if verb in ("wait", "sleep"):
                sec = float(tokens[1]) if len(tokens) > 1 else 1.0
                time.sleep(max(0.0, sec))
                print(f"Waited {sec}s")
                continue

            sub_args = parser.parse_args(tokens)
            sub_args.adb = args.adb
            sub_args.serial = args.serial
            sub_args.scrcpy_server = args.scrcpy_server

            if verb == "tap":
                x, y, w, h = _resolve_point(client, sub_args.x, sub_args.y, sub_args.norm, screen=(w, h))
                if ctrl_session is not None:
                    ctrl_session.tap(x, y, w, h)
                    print(f"Tapped ({x}, {y}) via scrcpy")
                else:
                    client.tap(x, y)
                    print(f"Tapped ({x}, {y})")
            elif verb == "double-tap":
                x, y, w, h = _resolve_point(client, sub_args.x, sub_args.y, sub_args.norm, screen=(w, h))
                get_ctrl().double_tap(x, y, w, h, interval_ms=sub_args.interval, hold_ms=sub_args.hold)
                print(f"Double-tapped ({x}, {y}) (interval={sub_args.interval}ms)")
            elif verb == "long-press":
                x, y, w, h = _resolve_point(client, sub_args.x, sub_args.y, sub_args.norm, screen=(w, h))
                get_ctrl().long_press(x, y, w, h, duration_ms=sub_args.duration)
                print(f"Long-pressed ({x}, {y}) ({sub_args.duration}ms)")
            elif verb in ("right-click", "two-finger-tap"):
                x1, y1, w, h = _resolve_point(client, sub_args.x, sub_args.y, sub_args.norm, screen=(w, h))
                if sub_args.x2 is not None and sub_args.y2 is not None:
                    x2, y2, _, _ = _resolve_point(client, sub_args.x2, sub_args.y2, sub_args.norm, screen=(w, h))
                else:
                    x2, y2 = _auto_second_finger(x1, y1, w, h, offset=sub_args.offset)
                get_ctrl().two_finger_tap(x1, y1, x2, y2, w, h, hold_ms=sub_args.hold, mode=sub_args.mode)
                print(f"Two-finger right-click ({x1}, {y1}) + ({x2}, {y2})")
            elif verb == "swipe":
                x1, y1, w, h = _resolve_point(client, sub_args.x1, sub_args.y1, sub_args.norm, screen=(w, h))
                x2, y2, _, _ = _resolve_point(client, sub_args.x2, sub_args.y2, sub_args.norm, screen=(w, h))
                if ctrl_session is not None:
                    ctrl_session.swipe(x1, y1, x2, y2, w, h, duration_ms=sub_args.duration)
                else:
                    client.swipe(x1, y1, x2, y2, sub_args.duration)
                print(f"Swiped ({x1}, {y1}) -> ({x2}, {y2}) in {sub_args.duration}ms")
            elif verb == "text" and sub_args.method in ("auto", "scrcpy") and not sub_args.clear:
                get_ctrl().set_clipboard(sub_args.content, paste=True)
                if sub_args.enter:
                    time.sleep(0.15)
                    client.keyevent("enter")
                print(f"Typed {len(sub_args.content)} chars via scrcpy: {sub_args.content!r}")
            else:
                close_ctrl()
                sub_args.func(client, sub_args)
                if verb == "inspect":
                    w, h = client.screen_size()
    finally:
        close_ctrl()


def _add_point_action_flags(sp: argparse.ArgumentParser) -> None:
    grp = sp.add_mutually_exclusive_group()
    grp.add_argument("--double", action="store_true", help="Double-tap via scrcpy control socket")
    grp.add_argument("--right", action="store_true", help="Two-finger simultaneous right-click via scrcpy")
    grp.add_argument("--long-press", action="store_true", help="Long-press via scrcpy control socket")
    sp.add_argument("--interval", type=int, default=60, help="Double-tap interval ms (default: 60)")
    sp.add_argument("--hold", type=int, default=70, help="Hold ms for tap/two-finger (default: 70)")
    sp.add_argument("--duration", type=int, default=650, help="Long-press duration ms (default: 650)")
    sp.add_argument("--right-mode", choices=["simultaneous", "hold-tap"], default="simultaneous")
    sp.add_argument(
        "--strict",
        action="store_true",
        help="Hard-block focus-change, ShareSheet, and [WARN:high-risk] taps instead of warning",
    )
    sp.add_argument(
        "--force",
        action="store_true",
        help="Suppress safety warnings / bypass --strict guard",
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ADB Agent Skill: precise UI clicking, multi-touch & UTF-8 text control")
    p.add_argument("--adb", help="Explicit path to adb executable (or set ADB_PATH)")
    p.add_argument("-s", "--serial", help="Device serial")
    p.add_argument("--scrcpy-server", help="Explicit path to scrcpy-server (or set SCRCPY_SERVER_PATH)")

    sub = p.add_subparsers(dest="cmd", required=True)

    sp_doc = sub.add_parser("doctor", help="Check adb, bundled scrcpy-server, Pillow, OCR, and connected device")
    sp_doc.set_defaults(func=cmd_doctor)

    sp_ins = sub.add_parser("inspect", help="Capture screen, dump UI XML / OCR, render SoM & optional pixel grid")
    sp_ins.add_argument("--xml-only", action="store_true", help="Fast UI XML dump only (skip screenshot & SoM)")
    sp_ins.add_argument("--no-xml", action="store_true", help="Skip uiautomator dump")
    sp_ins.add_argument("--ocr", action="store_true", help="Force RapidOCR text detection (hybrid with UI XML)")
    sp_ins.add_argument("--no-ocr", action="store_true", help="Disable automatic OCR fallback when XML is empty")
    sp_ins.add_argument("--grid", action="store_true", help="Always overlay semi-transparent pixel coordinate grid")
    sp_ins.add_argument("--no-grid", action="store_true", help="Disable auto pixel grid when UI XML is empty")
    sp_ins.set_defaults(func=cmd_inspect)

    sp_tid = sub.add_parser("tap-id", help="Tap/double-tap/right-click element [id] from last inspect")
    sp_tid.add_argument("element_id", type=int)
    sp_tid.add_argument("--offset-x", type=int, default=0)
    sp_tid.add_argument("--offset-y", type=int, default=0)
    _add_point_action_flags(sp_tid)
    sp_tid.set_defaults(func=cmd_tap_id)

    sp_tm = sub.add_parser("tap-match", help="Match UI XML or OCR element by text/desc/id and act on it")
    sp_tm.add_argument("query")
    sp_tm.add_argument("--index", type=int, default=0, help="Match index if multiple found")
    sp_tm.add_argument("--ocr", action="store_true", help="Skip XML and match directly via RapidOCR")
    sp_tm.add_argument("--cached", action="store_true", help="Match from last inspect state.json without re-capturing")
    _add_point_action_flags(sp_tm)
    sp_tm.set_defaults(func=cmd_tap_match)

    sp_tap = sub.add_parser("tap", help="Tap exact pixels or 0..1000 normalized coords")
    sp_tap.add_argument("x", type=float)
    sp_tap.add_argument("y", type=float)
    sp_tap.add_argument("--norm", action="store_true", help="Interpret x,y as 0..1000 normalized coords")
    sp_tap.set_defaults(func=cmd_tap)

    sp_dt = sub.add_parser("double-tap", help="Fast double-tap via scrcpy (works in Wine/emulators/games)")
    sp_dt.add_argument("x", type=float)
    sp_dt.add_argument("y", type=float)
    sp_dt.add_argument("--norm", action="store_true")
    sp_dt.add_argument("--interval", type=int, default=60, help="Gap between taps in ms (default: 60)")
    sp_dt.add_argument("--hold", type=int, default=25, help="Touch hold duration per tap in ms (default: 25)")
    sp_dt.set_defaults(func=cmd_double_tap)

    sp_lp = sub.add_parser("long-press", help="Long-press via scrcpy control socket")
    sp_lp.add_argument("x", type=float)
    sp_lp.add_argument("y", type=float)
    sp_lp.add_argument("--norm", action="store_true")
    sp_lp.add_argument("--duration", type=int, default=650, help="Hold duration in ms (default: 650)")
    sp_lp.set_defaults(func=cmd_long_press)

    sp_mt = sub.add_parser("multi-tap", help="Rapid sequential tapping over one or more x,y points")
    sp_mt.add_argument("points", nargs="+", type=_parse_point_arg, help="Points formatted as x,y")
    sp_mt.add_argument("--norm", action="store_true")
    sp_mt.add_argument("--interval", type=int, default=60, help="Delay between taps in ms (default: 60)")
    sp_mt.add_argument("--repeat", type=int, default=1, help="Repeat count across the point list")
    sp_mt.add_argument("--hold", type=int, default=25, help="Touch hold duration per tap in ms")
    sp_mt.set_defaults(func=cmd_multi_tap)

    sp_rc = sub.add_parser(
        "right-click",
        aliases=["two-finger-tap"],
        help="Two-finger simultaneous tap for emulator/Wine right-click",
    )
    sp_rc.add_argument("x", type=float)
    sp_rc.add_argument("y", type=float)
    sp_rc.add_argument("x2", nargs="?", type=float, help="Optional 2nd finger X (auto-offset if omitted)")
    sp_rc.add_argument("y2", nargs="?", type=float, help="Optional 2nd finger Y (auto-offset if omitted)")
    sp_rc.add_argument("--norm", action="store_true")
    sp_rc.add_argument("--offset", type=int, default=80, help="Auto-offset px for 2nd finger (default: 80)")
    sp_rc.add_argument("--hold", type=int, default=70, help="Hold duration ms (default: 70)")
    sp_rc.add_argument("--mode", choices=["simultaneous", "hold-tap"], default="simultaneous")
    sp_rc.set_defaults(func=cmd_right_click)

    sp_sw = sub.add_parser("swipe", help="Swipe pixels or 0..1000 normalized coords")
    sp_sw.add_argument("x1", type=float)
    sp_sw.add_argument("y1", type=float)
    sp_sw.add_argument("x2", type=float)
    sp_sw.add_argument("y2", type=float)
    sp_sw.add_argument("--duration", type=int, default=300)
    sp_sw.add_argument("--norm", action="store_true")
    sp_sw.set_defaults(func=cmd_swipe)

    sp_cr = sub.add_parser("crop", help="Crop a region from last screenshot with coordinate grid")
    sp_cr.add_argument("x1", type=float)
    sp_cr.add_argument("y1", type=float)
    sp_cr.add_argument("x2", type=float)
    sp_cr.add_argument("y2", type=float)
    sp_cr.add_argument("--norm", action="store_true")
    sp_cr.set_defaults(func=cmd_crop)

    sp_tx = sub.add_parser("text", help="Type UTF-8/Chinese/Emoji text into focused input")
    sp_tx.add_argument("content")
    sp_tx.add_argument("--clear", action="store_true", help="Clear existing input before typing")
    sp_tx.add_argument("--enter", action="store_true", help="Press Enter after typing")
    sp_tx.add_argument("--method", choices=["auto", "scrcpy", "adbkeyboard", "input"], default="auto")
    sp_tx.set_defaults(func=cmd_text)

    sp_key = sub.add_parser("key", help="Send keyevent (e.g. back, home, enter, del, paste, 66)")
    sp_key.add_argument("keycode")
    sp_key.set_defaults(func=cmd_key)

    sp_ch = sub.add_parser(
        "chain",
        help="Run multiple actions in one process (reuses scrcpy socket; supports 'wait <sec>')",
    )
    sp_ch.add_argument("steps", nargs="+", help="Quoted action strings, e.g. 'swipe 1000 500 880 419' 'wait 0.3' 'double-tap 1000 500'")
    sp_ch.set_defaults(func=cmd_chain)

    return p


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)
    parser = build_parser()
    args = parser.parse_args()
    if args.cmd == "doctor":
        cmd_doctor(args)
        return 0
    adb_path = find_adb(args.adb)
    client = AdbClient(adb_path, args.serial)
    args.func(client, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
