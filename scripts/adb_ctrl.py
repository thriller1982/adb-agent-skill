"""ADB Agent Skill Controller:
1. Precise UI clicking via UIAutomator XML tree + Set-of-Mark (SoM) annotated screenshots + Grid crop zoom.
2. Full UTF-8 / Chinese / Emoji text typing via bundled scrcpy-server 3.1 control socket (zero APK install),
   with optional ADBKeyboard and `adb shell input` fallbacks.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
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
            f'Pillow is required for SoM/crop image rendering. Install via: pip install -r "{req}"'
        ) from exc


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


def render_som_image(raw_path: Path, som_path: Path, elements: list[dict[str, Any]]) -> None:
    Image, ImageDraw, _ = _require_pil()
    with Image.open(raw_path).convert("RGB") as im:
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


def inject_text_scrcpy(client: AdbClient, text: str, paste: bool = True, server_path: str | None = None) -> None:
    srv_path = find_scrcpy_server(client.adb, server_path)
    remote_jar = _ensure_scrcpy_jar(client, srv_path)
    # scrcpy Options.parse uses Java Integer.parseInt(scid, 16), so scid must fit in signed 31-bit int.
    scid = f"{secrets.randbelow(0x7FFFFFFF):08x}"

    cmd = [
        *client._base_cmd(),
        "shell",
        (
            f"CLASSPATH={remote_jar} app_process / com.genymobile.scrcpy.Server 3.1 "
            f"scid={scid} tunnel_forward=true video=false audio=false control=true "
            f"cleanup=false log_level=error"
        ),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    local_port: str | None = None
    try:
        ready = False
        for _ in range(40):
            if proc.poll() is not None:
                out = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
                raise RuntimeError(f"scrcpy-server exited prematurely: {out}")
            unix_out = client.shell("grep", f"scrcpy_{scid}", "/proc/net/unix", check=False)
            if scid in unix_out:
                ready = True
                break
            time.sleep(0.08)
        if not ready:
            raise TimeoutError("Timed out waiting for scrcpy-server socket.")

        fwd = client.run("forward", "tcp:0", f"localabstract:scrcpy_{scid}")
        local_port = fwd.stdout.strip()
        port_num = int(local_port)

        with socket.create_connection(("127.0.0.1", port_num), timeout=5) as sock:
            sock.settimeout(3.0)
            # scrcpy 3.1 handshake: 1-byte dummy + 64-byte device name
            _recv_exact(sock, 65)

            seq = 1
            payload = text.encode("utf-8")
            # ControlMessage.TYPE_SET_CLIPBOARD = 9
            msg = struct.pack("!BQ?I", 9, seq, paste, len(payload)) + payload
            sock.sendall(msg)

            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                msg_type = _recv_exact(sock, 1)[0]
                if msg_type == 1:
                    ack_seq = struct.unpack("!Q", _recv_exact(sock, 8))[0]
                    if ack_seq == seq:
                        break
                elif msg_type == 0:
                    clip_len = struct.unpack("!I", _recv_exact(sock, 4))[0]
                    if clip_len > 0:
                        _recv_exact(sock, clip_len)
                elif msg_type == 2:
                    _, data_len = struct.unpack("!HH", _recv_exact(sock, 4))
                    if data_len > 0:
                        _recv_exact(sock, data_len)
                else:
                    break
            time.sleep(0.15)
    finally:
        if local_port:
            client.run("forward", "--remove", f"tcp:{local_port}", check=False)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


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

    try:
        client = AdbClient(adb_path, args.serial)
        model = client.shell("getprop", "ro.product.model", check=False)
        android_ver = client.shell("getprop", "ro.build.version.release", check=False)
        wm_size = " | ".join(client.shell("wm", "size", check=False).splitlines())
        imes = client.shell("ime", "list", "-s", check=False).splitlines()
        print(f"DEVICE: {client.serial} ({model}, Android {android_ver})")
        print(f"SCREEN: {wm_size}")
        print(f"IMES: {', '.join(imes) if imes else 'none'}")
    except Exception as exc:
        print(f"DEVICE: NOT_CONNECTED ({exc})")


def cmd_inspect(client: AdbClient, args: argparse.Namespace) -> None:
    raw_path, som_path, xml_path, state_path = _state_paths(client.serial)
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

    som_warning = ""
    if elements:
        try:
            render_som_image(raw_path, som_path, elements)
        except Exception as exc:
            som_warning = str(exc)
            shutil.copyfile(raw_path, som_path)
    else:
        shutil.copyfile(raw_path, som_path)

    state = {
        "serial": client.serial,
        "width": w,
        "height": h,
        "raw_path": str(raw_path),
        "som_path": str(som_path),
        "elements": elements,
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"DEVICE: {client.serial}  SIZE: {w}x{h}")
    print(f"RAW: {raw_path}")
    print(f"SOM: {som_path}")
    if not xml_ok:
        print(f"UI_XML_WARNING: {xml_err}")
    if som_warning:
        print(f"SOM_WARNING: {som_warning}")
    print(f"ELEMENTS ({len(elements)}):")
    for el in elements:
        parts = [f"[{el['id']}]", el["class"]]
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
        parts.append(f"center=({el['center'][0]},{el['center'][1]})")
        parts.append(f"bounds={el['bounds']}")
        print(" ".join(parts))


def cmd_tap_id(client: AdbClient, args: argparse.Namespace) -> None:
    state = _load_state(client.serial)
    target = next((e for e in state["elements"] if e["id"] == args.element_id), None)
    if not target:
        raise ValueError(f"Element id [{args.element_id}] not found in last inspect state.")
    cx, cy = target["center"]
    cx += args.offset_x
    cy += args.offset_y
    client.tap(cx, cy)
    print(f"Tapped [{args.element_id}] at ({cx}, {cy}) text={target['text']!r} desc={target['desc']!r}")


def cmd_tap_match(client: AdbClient, args: argparse.Namespace) -> None:
    raw_path, _, xml_path, _ = _state_paths(client.serial)
    w, h = client.screencap(raw_path)
    client.dump_ui_xml(xml_path)
    elements = parse_ui_elements(xml_path, w, h)
    q = args.query
    matches = [
        e for e in elements
        if (q in e["text"]) or (q in e["desc"]) or (q == e["resource_id"])
    ]
    if not matches:
        raise ValueError(f"No UI element matching {q!r} found.")
    idx = min(args.index, len(matches) - 1)
    target = matches[idx]
    cx, cy = target["center"]
    client.tap(cx, cy)
    print(f"Tapped match #{idx} for {q!r} at ({cx}, {cy}) text={target['text']!r} desc={target['desc']!r}")


def cmd_tap(client: AdbClient, args: argparse.Namespace) -> None:
    if args.norm:
        raw_path, _, _, _ = _state_paths(client.serial)
        w, h = client.screencap(raw_path)
        x = round(args.x / 1000.0 * w)
        y = round(args.y / 1000.0 * h)
    else:
        x, y = round(args.x), round(args.y)
    client.tap(x, y)
    print(f"Tapped ({x}, {y})")


def cmd_swipe(client: AdbClient, args: argparse.Namespace) -> None:
    if args.norm:
        raw_path, _, _, _ = _state_paths(client.serial)
        w, h = client.screencap(raw_path)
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="ADB Agent Skill: precise UI clicking & UTF-8 text control")
    p.add_argument("--adb", help="Explicit path to adb executable (or set ADB_PATH)")
    p.add_argument("-s", "--serial", help="Device serial")
    p.add_argument("--scrcpy-server", help="Explicit path to scrcpy-server (or set SCRCPY_SERVER_PATH)")

    sub = p.add_subparsers(dest="cmd", required=True)

    sp_doc = sub.add_parser("doctor", help="Check adb, bundled scrcpy-server, Pillow, and connected device")
    sp_doc.set_defaults(func=cmd_doctor)

    sp_ins = sub.add_parser("inspect", help="Capture screen, dump UI XML, render SoM image & element table")
    sp_ins.add_argument("--no-xml", action="store_true", help="Skip uiautomator dump (screenshot only)")
    sp_ins.set_defaults(func=cmd_inspect)

    sp_tid = sub.add_parser("tap-id", help="Tap element by [id] from last inspect")
    sp_tid.add_argument("element_id", type=int)
    sp_tid.add_argument("--offset-x", type=int, default=0)
    sp_tid.add_argument("--offset-y", type=int, default=0)
    sp_tid.set_defaults(func=cmd_tap_id)

    sp_tm = sub.add_parser("tap-match", help="Dump UI XML and tap element matching text/desc/id")
    sp_tm.add_argument("query")
    sp_tm.add_argument("--index", type=int, default=0, help="Match index if multiple found")
    sp_tm.set_defaults(func=cmd_tap_match)

    sp_tap = sub.add_parser("tap", help="Tap exact pixels or 0..1000 normalized coords")
    sp_tap.add_argument("x", type=float)
    sp_tap.add_argument("y", type=float)
    sp_tap.add_argument("--norm", action="store_true", help="Interpret x,y as 0..1000 normalized coords")
    sp_tap.set_defaults(func=cmd_tap)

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

    return p


def main() -> int:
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
