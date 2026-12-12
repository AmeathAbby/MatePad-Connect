# MatePad Connect v0.2.0

- Windows 界面采用浅色玻璃渐变、圆角面板与胶囊模式切换，并新增应用图标。
- Windows 程序和鸿蒙 App 都提供 USB 有线扩展屏与局域网远程控制入口。
- USB 模式默认使用 1080p、目标 60 FPS 的 H.264，保留 JPEG 兼容模式。正常停止后关闭虚拟屏。
- 局域网模式保留沉浸全屏、可拖动悬浮球、Windows 原生触控、鸿蒙输入法、平板声音播放、电脑静音及图片隐私屏保。
- Windows EXE 适用于 Windows 11 x64。Windows 发行文件未做 Authenticode 签名。运行需要 FFmpeg，USB 模式另需 HDC 和已签名的 Virtual Display Driver。
- 本地鸿蒙 HAP 使用当前 MatePad 的真机调试签名。其他设备从鸿蒙源码重新生成调试签名和安装包。

详细的安装、操作和排查步骤见 [README](README.md)。
