# MatePad Connect

[![GitHub Release](https://img.shields.io/github/v/release/AmeathAbby/WiredProjectTo_HarmonyOS_Pad?sort=semver&display_name=tag&label=release)](https://github.com/AmeathAbby/WiredProjectTo_HarmonyOS_Pad/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2011%20x64%20%7C%20HarmonyOS-4c6ef5)](README.md#模式与依赖)

MatePad Connect 将 **USB 有线扩展屏**和 **局域网远程控制**集成到同一个 Windows 程序与同一个 HarmonyOS App。Windows 主窗口有两个标签，平板主页有两个入口。

## 模式与依赖

| 项目 | USB 有线扩展屏 | 局域网远程控制 |
| --- | --- | --- |
| 画面 | 平板显示新增的 Windows 扩展桌面，可把窗口拖过去 | 平板显示 Windows 当前主屏 |
| 连接 | USB 数据线，使用 HDC USB 调试和反向转发 | 同一局域网，以太网和 Wi-Fi 可以混用 |
| 平板输入 | 接收扩展画面 | Windows 原生触控，以及 HarmonyOS 输入法发送文字 |
| 声音 | — | WASAPI 回环，可独立开启平板播放和 Windows 默认输出静音 |
| Windows 权限 | 管理员授权，用于启停虚拟显示驱动 | 以当前登录用户的普通权限运行 |
| Windows 依赖 | FFmpeg、HDC、Virtual Display Driver | FFmpeg |

目标设备为 Huawei MatePad Air（LRT-W20）和 Windows 11 x64。鸿蒙工程使用 DevEco Studio 26.0.1，编译目标 API 26.0.1，最低兼容声明为 API 12。其他设备和系统版本需要按实际机型验证。

两个模式在 Windows 程序中一次运行一个。若从 USB 的管理员窗口切换到局域网远控，先停止 USB、关闭窗口，再正常双击 EXE 后选择局域网标签。

## 安装与准备

1. 在 Windows 中运行 `release/MatePad-Connect-Windows.exe`。EXE 内置 Python 运行时。已有版本也请在启动新版前退出，以释放远控端口。
2. 在平板安装 `release/MatePad-Connect-HarmonyOS-device-debug.hap`。随附包已使用当前 MatePad 的真机调试签名，资料中的包名为 `com.matepadusb.lancontrol`，在签名一致时可覆盖先前的局域网 App。其他平板需要重新签名。
3. Windows 准备 `ffmpeg.exe`，放在 EXE 旁或加入 `PATH`。USB H.264 模式需要 FFmpeg 提供 `libx264`。本机已有 FFmpeg。
4. USB 模式另需配置 HDC 和已签名的 Virtual Display Driver。HDC 可使用 DevEco Studio SDK 自带版本，或把相匹配的 HDC 工具及它需要的 DLL 放在 EXE 旁。项目识别硬件 ID 为 `Root\MttVDD` 的单个驱动设备。可在 [Virtual Display Driver 发布页](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases)获取对应版本。

如需手动安装 HAP，可在 DevEco Studio 中连接已授权的设备，或在 PowerShell 执行以下命令。

```powershell
hdc list targets -v
hdc install .\release\MatePad-Connect-HarmonyOS-device-debug.hap
```

## USB 有线扩展屏

1. 用支持数据传输的 USB-C 线连接平板。解锁平板，开启 USB 调试，并允许这台电脑调试。
2. 在 Windows 打开「USB 有线扩展屏」标签，点击「开始扩展」，接受 Windows 管理员授权。程序启用虚拟显示设备，检测新增扩展屏，并通过 HDC 打开同一个 MatePad Connect App。
3. 默认启用 1080p、目标 60 帧/秒的 H.264 低延迟模式。默认档位是目标参数，实际呈现帧率和端到端时延随编码器、桌面内容、硬件解码和 USB 状况变化。取消勾选后可使用 JPEG 模式，并在 Windows 端选发送宽度、帧率上限和 JPEG 质量。
4. 在 Windows「设置 → 系统 → 屏幕」选择虚拟显示器，设为「扩展这些显示器」，按需调整分辨率、缩放与相对位置。对于 1080p60 默认模式，先用 `1920 × 1080` 和驱动提供的 60 Hz 档位。把窗口拖到扩展屏即可在平板查看。
5. 用完点「停止 / 关闭虚拟屏」或关闭 Windows 程序，等待状态显示已经关闭。正常断开 USB 也会清理本次会话。若 Windows 进程被强制终止，重开程序并点「停止 / 关闭虚拟屏」以关闭驱动设备。

USB 画面服务仅绑定回环地址。每次连接创建独立会话地址和 HDC 反向转发，退出时清理本次转发。此模式只传扩展屏画面。

## 局域网远程控制

1. 让平板和电脑连到同一局域网。在 Windows 正常双击 EXE，打开「局域网远程控制」标签，选择当前网卡的 IPv4 地址。
2. 如需自定义屏保，先点「选择图片」。支持 PNG、JPEG、BMP 和 WebP。然后点「启动服务」，复制完整配对串。
3. 在平板打开「局域网远程控制」，粘贴配对串，点「连接电脑」。画面进入沉浸全屏并保留 Windows 主屏比例，比例不同的边缘会留空。
4. 在平板直接点按、拖动或使用多指触控。轻点悬浮球展开选项，按住拖动可调整位置。进入可识别的 Windows 文本框时会自动弹出鸿蒙输入法。若自绘编辑器未自动弹出，先点编辑区，再从悬浮球选「输入法」。选词后点「发送」。
5. 悬浮球里的「在平板播放电脑声音」和「静音电脑扬声器」可以单独或同时开启。程序使用 Windows 默认播放设备进行回环采集，正常断开、停止或会话超时后会恢复原来的静音状态。
6. 打开「开启电脑隐私屏保」会用图片或纯黑遮住 Windows 主屏。本地图按比例铺满并居中裁剪，类似 Windows 11 的「填充」。远程画面继续显示桌面。Windows 会话保持解锁。电脑端按 `Ctrl+Alt+F12` 可撤下遮罩。
7. 用完可在平板悬浮球中选「断开连接」，也可点 Windows 的「停止」。Windows 服务仅在手动启动后运行。

服务使用 TCP `49381`。Windows 防火墙如需放行，可把远程地址限定为平板当前 IP，把本地地址限定为 Windows 网卡的局域网 IP。地址变更后需更新对应规则。请勿把端口映射到公网。配对串包含会话凭据和 TLS 证书指纹，重新启动服务会更换配对串。鸿蒙端核验证书指纹后才提交配对凭据。

## 从源码构建

```text
MatePad-Connect/
├─ README.md
├─ GITHUB-PUBLISH-PROMPT.md
├─ windows/       Windows 双模式入口、采集、输入、音频与屏保
├─ harmonyos/     HarmonyOS 双模式 ArkTS 工程
└─ release/       Windows EXE、当前设备调试 HAP 和校验信息
```

### Windows x64

使用带 Tk 的 Python 3.12。建议在项目根目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\windows\requirements.txt
.\windows\build.ps1 -Python .\.venv\Scripts\python.exe
```

也可以在装完依赖后运行 `.\.venv\Scripts\python.exe .\windows\app.py` 进行开发。Windows 安装的 FFmpeg、HDC 和 VDD 由运行环境提供，EXE 不捆绑这些外部工具或驱动。

### HarmonyOS

1. 在 DevEco Studio 打开 `harmonyos`。连接目标平板并授权 HDC。
2. 打开「项目结构 → 项目 → 签名配置」，登录自己的华为账号，生成包含该设备的调试签名。将 `default` 产品关联到生成的签名配置。若使用自己的包名，还要同步更新 `AppScope/app.json5`、项目级 `build-profile.json5` 和 Windows 的 `windows/send.py` 中的 `BUNDLE`。
3. 在 DevEco 运行 `entry`，或用 IDE 构建已签名的 HAP。默认输出在 `harmonyos/entry/build/default/outputs/default/`。

桌面源码目录不包含私钥、证书配置或 provisioning 文件。随附设备调试 HAP 可用于本机交付，发布给其他用户时请用面向该分发渠道的签名与审核流程。

## 排查

| 现象 | 检查 |
| --- | --- |
| Windows 找不到平板 | 更换 USB 数据线或接口，保持解锁，检查 `hdc list targets -v` 是否显示 USB Connected |
| 虚拟扩展屏没有出现 | 检查 VDD 硬件 ID、是否已安装，以及 Windows 是否启用扩展显示。仅保留一块由该程序管理的虚拟屏 |
| H.264 无画面 | 检查 FFmpeg 的 `libx264` 可用性，再试 JPEG 档位定位采集或解码问题 |
| 远控连接超时 | 检查 IP、TCP 49381、防火墙和路由器 AP 隔离 |
| 远控证书提示不匹配 | 退出旧版 Windows 服务，使用本次启动新生成的完整配对串 |
| 远控无法点系统提示 | Windows 普通权限会话受系统权限边界限制，管理员窗口及 UAC 安全桌面需在电脑本地操作 |
| 声音切换后无输出 | 检查 Windows 默认播放设备，切换输出设备后可重开远控会话 |
| 隐私屏保需要在电脑撤掉 | 按 `Ctrl+Alt+F12` 或停止远控服务 |

## 发布说明

整合版已在 MatePad Air 与 Windows 11 上验证两个入口。USB 真机测试创建了 1920 × 1080 扩展屏，收到 H.264 画面确认，停止后 VDD 回到禁用状态。局域网真机测试显示了 Windows 主屏并展开了平板悬浮菜单。Windows EXE 也从发行目录启动并响应了局域网服务。USB 测试未测量端到端延迟。

`release/` 是本地发行目录。Git 仓库提交源码，EXE 可作为 GitHub Release 附件。针对单台设备的调试 HAP 留在本地，公开鸿蒙安装包应使用适合分发的签名。校验文件可用 `Get-FileHash -Algorithm SHA256` 对照。

外部 FFmpeg 不随发行分发，若日后需要捆绑，参考 [FFmpeg 许可说明](https://ffmpeg.org/legal.html)。GitHub 的附件发布操作参见 [GitHub Releases 文档](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)。
