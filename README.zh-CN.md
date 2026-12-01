# adb-agent-skill

[English](README.md) | 简体中文

面向大模型 Agent 的轻量级 Android ADB 控制 Skill 与命令行工具，核心解决原生 ADB 控机时**无法精细点击**与**无法直接键入中文/UTF-8 文本**的两大痛点——**无需在手机安装任何 APK，也无需切换手机当前输入法**。

## 为什么需要这个项目？

大模型直接调用原生 `adb` 操作手机时，通常会卡在两个问题上：

1. **点击不准**：让多模态模型直接看截图输出绝对像素坐标 `(x, y)`，极易在密集列表、小图标或“物理分辨率与系统渲染分辨率不一致”的设备上点偏。
2. **打不出中文**：原生 `adb shell input text` 底层只模拟英文键值，遇到中文、Emoji、空格和特殊标点会直接丢字或被 shell 截断。

`adb-agent-skill` 的解决方式：

| 能力 | 实现方案 | 优势 |
| :--- | :--- | :--- |
| **精细点击** | `uiautomator` 控件树 + **Set-of-Mark (SoM)** 编号标注图 | 大模型只需选编号 `[id]`，脚本自动点击控件几何中心，100% 命中 |
| **非原生界面兜底** | `0..1000` 归一化坐标 + **局部放大网格裁剪**（`crop`） | 兼容 WebView、Flutter、游戏等拿不到 XML 节点的界面 |
| **中文 / UTF-8 输入** | 内置 **`scrcpy-server` v3.1** 控制通道（`SET_CLIPBOARD` + `paste=True`） | **零 APK 安装、不切输入法**，原生支持中英文、标点、Emoji 与换行 |
| **输入备选回退** | 支持 `ADBKeyboard` Base64 广播与转义 ASCII `input` | 遇到禁用剪贴板的特殊输入框时可平滑回退 |

## 运行环境要求

- **Python**：3.10+
- **ADB**：Android Platform Tools（通过 `PATH`、`ANDROID_HOME`、`ANDROID_SDK_ROOT`、`ADB_PATH` 或 `--adb` 自动发现）
- **Python 依赖**：`Pillow >= 10.0.0`（仅 `inspect` 绘制 SoM 框和 `crop` 裁图需要；`text`、`key`、`tap`、`swipe`、`tap-match` 可纯靠标准库运行）
- **手机端**：开启「USB 调试」的 Android 真机或模拟器

## 快速开始

### 1. 安装

将仓库克隆到 Agent 的全局或项目 Skills 目录（例如 `~/.agents/skills/adb-agent-skill`）：

```bash
git clone https://github.com/thriller1982/adb-agent-skill.git
cd adb-agent-skill
pip install -r requirements.txt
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
DEVICE: ABC123456789 (Android 15)
SCREEN: Physical size: 1260x2800 | Override size: 1080x2400
```

### 3. 标准使用流程

```bash
# 1. 截屏 + 导出控件树 + 生成带编号的 som.png
python scripts/adb_ctrl.py inspect

# 2. 按编号精确点击控件中心
python scripts/adb_ctrl.py tap-id 12

# 3. 直接向焦点输入框键入中文/英文/标点（支持先清空再回车）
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
| `doctor` | 检查 ADB、内置 `scrcpy-server`、Pillow 与设备信息 | `python scripts/adb_ctrl.py doctor` |
| `inspect` | 截屏、导出 UI XML 并生成带编号的 `som.png` | `python scripts/adb_ctrl.py inspect` |
| `tap-id <id>` | 点击上次 `inspect` 结果中对应 `[id]` 的控件中心 | `python scripts/adb_ctrl.py tap-id 5` |
| `tap-match <query>` | 实时匹配文本 / `content-desc` / `resource-id` 并点击 | `python scripts/adb_ctrl.py tap-match "搜索"` |
| `tap <x> <y>` | 点击像素坐标（加 `--norm` 使用 `0..1000` 归一化坐标） | `python scripts/adb_ctrl.py tap 500 300 --norm` |
| `swipe <x1> <y1> <x2> <y2>` | 滑动手势（支持 `--duration <ms>` 与 `--norm`） | `python scripts/adb_ctrl.py swipe 500 800 500 200 --norm` |
| `crop <x1> <y1> <x2> <y2>` | 局部裁剪放大并叠加像素刻度网格（支持 `--norm`） | `python scripts/adb_ctrl.py crop 0 0 1000 350 --norm` |
| `text <content>` | 输入 UTF-8 文本（支持 `--clear`、`--enter`、`--method`） | `python scripts/adb_ctrl.py text "开发者选项" --clear` |
| `key <keycode>` | 发送按键事件（支持 `back`、`home`、`enter`、`del`、`paste` 等） | `python scripts/adb_ctrl.py key back` |

## 环境变量说明

- `ADB_PATH`：指定你日常正在使用的 `adb` 路径（例如 QtScrcpy 或模拟器目录内的 `adb.exe`），避免多版本 `adb` 争抢 `5037` 端口导致投屏或模拟器断连。
- `SCRCPY_SERVER_PATH`：覆盖默认的 `scrcpy-server` 路径（需兼容 3.1 控制协议）。
- `ANDROID_HOME` / `ANDROID_SDK_ROOT`：用于自动查找 Android SDK `platform-tools` 中的 `adb`。

## 已知边界与注意事项

- **禁止粘贴的特殊控件**：极少数银行 App 安全密码键盘或游戏自绘输入框会屏蔽系统粘贴；此时可先在手机安装 [ADBKeyboard](https://github.com/senzhk/ADBKeyBoard)，再通过 `--method adbkeyboard` 键入。
- **高帧率动画页面**：视频播放等高频刷新界面可能导致 `uiautomator dump` 超时；脚本会自动尝试 `--compressed` 重试，也可传 `--no-xml` 仅截屏后用 `crop` + `tap --norm` 定位。

## 开源协议与第三方声明

- 本项目基于 **Apache License 2.0** 开源，详见 [LICENSE](LICENSE)。
- `assets/scrcpy-server` 为未修改的 [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) v3.1 服务端二进制文件（Apache-2.0），版权与声明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
