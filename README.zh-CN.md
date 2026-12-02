# adb-agent-skill

[English](README.md) | 简体中文

面向大模型 Agent 的轻量级 Android ADB 控制 Skill 与命令行工具，覆盖**原生 Android App** 与 **Winlator / Wine / 游戏模拟器**场景，解决**精细点击**、**快速双击 / 多点连点 / 双指右键**、**无控件树 OCR 定位**以及**免装 APK 直接键入中文 / UTF-8 文本**四大痛点。

## 为什么需要这个项目？

大模型直接调用原生 `adb` 控机时通常会遇到四类障碍：

1. **点击不准**：让模型直接猜原始截图坐标 `(x, y)`，在密集列表、小图标或“物理分辨率与渲染分辨率不一致”的设备上极易点偏。
2. **打不出中文**：原生 `adb shell input text` 仅支持 ASCII 键值，中文、Emoji、空格和特殊标点会被丢弃或截断。
3. **双击太慢 & 无法双指右键**：每次调用 `adb shell input tap` 都要冷启动进程（`300–800ms`），超过 Wine/系统的双击判定阈值（`< 300ms`），且原生 `input` 无法同时按住两个坐标触发模拟器双指右键。
4. **模拟器 / 游戏无控件树**：在 Winlator（`SurfaceView`）或游戏界面中，`uiautomator dump` 返回 0 个控件节点。

`adb-agent-skill` 的完整解法：

| 能力 | 实现方案 | 优势 |
| :--- | :--- | :--- |
| **精细点击** | `uiautomator` 控件树 + **Set-of-Mark (SoM)** 编号框 | 模型只需选编号 `[id]`，脚本精确命中控件几何中心 |
| **模拟器 / 游戏文字识别** | 可选离线 **RapidOCR**（`requirements-ocr.txt`） | 控件树为空时自动兜底（也支持 `--ocr` 混合识别），统一编入 `[id]` |
| **视觉坐标辅助** | **全图半透明像素刻度网**（`--grid`） + 局部放大 **`crop`** | 无控件/无文字图标时自动叠加像素坐标网，告别盲猜 |
| **高速双击 / 连点 / 双指右键** | 内置 **`scrcpy-server` v3.1** `TYPE_INJECT_TOUCH_EVENT` | 毫秒级 `double-tap`、`multi-tap`、`long-press` 与双指并发 `right-click` |
| **中文 / UTF-8 输入** | 内置 **`scrcpy-server` v3.1** `SET_CLIPBOARD` + `paste=True` | **零 APK 安装、不切输入法**，支持中英文、标点、Emoji 与换行 |
| **批处理 Python API** | 可直接 `import adb_ctrl`（`dump_ui_tree`、`find_nodes`、`keep_awake_ping`）+ `--xml-only` | 无需每步截屏或重复造轮子，语义匹配不怕列表滚动错位 |
| **柔性安全护栏** | `FOCUS:` 跟踪 + 分享面板警告 + 可选 `--strict` | 发现误入系统分享页或高危按钮时即时警告，不死板阻断正常流程 |

## 运行环境要求

- **Python**：3.10+
- **ADB**：Android Platform Tools（通过 `PATH`、`ANDROID_HOME`、`ANDROID_SDK_ROOT`、`ADB_PATH` 或 `--adb` 自动发现）
- **核心依赖**：`Pillow >= 10.0.0`（仅绘制 SoM / 网格 / 裁剪图需要）
- **可选 OCR 依赖**：`rapidocr-onnxruntime >= 1.2.3`（用于 Wine / 模拟器 / 游戏文字坐标识别）
- **手机端**：开启「USB 调试」的 Android 真机或模拟器

## 快速开始

### 1. 安装

```bash
git clone https://github.com/thriller1982/adb-agent-skill.git
cd adb-agent-skill
pip install -r requirements.txt

# 可选：为 Wine / Winlator / 游戏启用本地离线 OCR 定位
pip install -r requirements-ocr.txt
```

### 2. 环境自检

```bash
python scripts/adb_ctrl.py doctor
```

示例输出：

```text
ADB: /path/to/platform-tools/adb
SCRCPY_SERVER: .../adb-agent-skill/assets/scrcpy-server (90640 bytes)
PILLOW: OK
OCR: RapidOCR (v1) OK
DEVICE: ABC123456789 (Android 15)
SCREEN: Physical size: 1260x2800 | Override size: 1080x2400 | Active: 2400x1080
```

### 3. 标准使用流程

```bash
# 1. 感知屏幕（控件树 -> 为空时自动 OCR -> 叠加全图半透明像素刻度网）
python scripts/adb_ctrl.py inspect --grid

# 2. 按编号执行单击 / 快速双击 / 双指右键
python scripts/adb_ctrl.py tap-id 12
python scripts/adb_ctrl.py tap-id 12 --double
python scripts/adb_ctrl.py tap-id 12 --right

# 3. 直接按坐标执行快速双击 / 多点连点 / 双指右键
python scripts/adb_ctrl.py double-tap 300 72 --interval 60
python scripts/adb_ctrl.py multi-tap 300,72 500,200 --interval 60 --repeat 2
python scripts/adb_ctrl.py right-click 500 500

# 4. 直接向焦点输入框键入中文 / UTF-8 文本
python scripts/adb_ctrl.py text "你好世界 Hello 123!" --clear --enter
```

## 命令速查

全局参数（需放在子命令之前）：

- `--adb <path>`：显式指定 `adb` / `adb.exe` 路径（优先级高于 `ADB_PATH` 和 `PATH`）
- `-s, --serial <serial>`：多设备连接时指定设备序列号
- `--scrcpy-server <path>`：显式指定 `scrcpy-server` 路径（默认使用内置 `assets/scrcpy-server`）

子命令列表：

| 命令 | 说明 | 示例 |
| :--- | :--- | :--- |
| `doctor` | 检查 ADB、`scrcpy-server`、Pillow、OCR 与设备信息 | `python scripts/adb_ctrl.py doctor` |
| `inspect` | 截屏 + 控件树 / OCR（`--xml-only`、`--no-xml`、`--ocr`、`--grid`） | `python scripts/adb_ctrl.py inspect --no-xml` |
| `tap-id <id>` | 对 `[id]` 执行点击（支持 `--double`、`--right`、`--long-press`、`--strict`） | `python scripts/adb_ctrl.py tap-id 5 --double` |
| `tap-match <query>` | 匹配控件或 OCR（支持 `--cached`、`--ocr`、`--double`、`--right`） | `python scripts/adb_ctrl.py tap-match "搜索" --cached` |
| `chain <step> ...` | 单进程串联多步操作 + `wait` + `inspect`（复用连接大幅提速） | `python scripts/adb_ctrl.py chain "swipe 1000 500 880 419" "wait 0.3" "double-tap 1000 500"` |
| `tap <x> <y>` | 单击像素坐标（`--norm` 使用 `0..1000` 归一化坐标） | `python scripts/adb_ctrl.py tap 500 300 --norm` |
| `double-tap <x> <y>` | 走 `scrcpy` 毫秒级快速双击（`--interval 60`、`--norm`） | `python scripts/adb_ctrl.py double-tap 300 72` |
| `long-press <x> <y>` | 走 `scrcpy` 长按（`--duration 650`、`--norm`） | `python scripts/adb_ctrl.py long-press 500 500` |
| `multi-tap <x,y> ...` | 多点高速连点（支持 `--interval`、`--repeat`、`--norm`） | `python scripts/adb_ctrl.py multi-tap 100,200 300,400 --repeat 3` |
| `right-click <x> <y> [x2 y2]` | 双指同时点击右键（`--mode simultaneous\|hold-tap`，`--offset 80`） | `python scripts/adb_ctrl.py right-click 500 500` |
| `swipe <x1> <y1> <x2> <y2>` | 滑动手势（支持 `--duration <ms>` 与 `--norm`） | `python scripts/adb_ctrl.py swipe 500 800 500 200 --norm` |
| `crop <x1> <y1> <x2> <y2>` | 局部裁剪放大并叠加像素刻度网格（支持 `--norm`） | `python scripts/adb_ctrl.py crop 0 0 1000 350 --norm` |
| `text <content>` | 输入 UTF-8 文本（支持 `--clear`、`--enter`、`--method`） | `python scripts/adb_ctrl.py text "开发者选项" --clear` |
| `key <keycode>` | 发送按键事件（支持 `back`、`home`、`enter`、`del`、`paste` 等） | `python scripts/adb_ctrl.py key back` |

## 环境变量说明

- `ADB_PATH`：指定你日常正在使用的 `adb` 路径（例如 QtScrcpy 或模拟器目录内的 `adb.exe`），避免多版本 `adb` 争抢 `5037` 端口。
- `SCRCPY_SERVER_PATH`：覆盖默认的 `scrcpy-server` 路径（需兼容 3.1 控制协议）。
- `ANDROID_HOME` / `ANDROID_SDK_ROOT`：用于自动查找 Android SDK `platform-tools` 中的 `adb`。

## 注意事项与已知边界

- **模拟器的触控板模式 vs 触屏模式**：像 Winlator 在「相对触控板模式」下，点击任意位置会作用于当前鼠标光标处而非直接跳过去；如需绝对坐标点击，建议将容器输入切换为「触屏模式」或先拖动光标对齐目标。
- **禁止粘贴的特殊控件**：极少数银行 App 安全键盘或游戏自绘输入框会屏蔽系统粘贴；此时可先在手机安装 [ADBKeyboard](https://github.com/senzhk/ADBKeyBoard)，再通过 `--method adbkeyboard` 键入。
- **高帧率动画页面**：视频等高频刷新界面可能导致 `uiautomator dump` 超时；脚本会自动尝试 `--compressed` 重试，并支持自动 OCR 与 `--grid` 兜底。

## 开源协议与第三方声明

- 本项目基于 **Apache License 2.0** 开源，详见 [LICENSE](LICENSE)。
- `assets/scrcpy-server` 为未修改的 [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) v3.1 服务端二进制文件（Apache-2.0），版权与声明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
