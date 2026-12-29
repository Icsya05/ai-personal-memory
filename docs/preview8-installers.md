# 0.7.0-preview.8 本地候选

Windows 原生安装包使用 .NET Framework 4.x 编译器，普通 Windows x64 用户无需单独安装 Python。安装包按当前用户写入版本目录并更新桌面和开始菜单快捷方式。安装阶段不会打开记忆库。跨版本保留旧程序路径，已指向旧程序的 MCP 客户端仍可用；需要切换时，从新版导出对应连接配置。选装的本机模型仍在原目录，可按需放到新版的 models/e5-small。

在仓库根目录，先生成并验收便携 ZIP，随后运行：

```powershell
python -X utf8 -m tools.build_windows_installer <便携ZIP> <Setup.exe> --version 0.7.0-preview.8
```

与便携 ZIP 使用同一负载。默认项目是否预填由嵌入的 ZIP 决定。私有首尔候选只用于本地验收。新目录在解压完整后才启用。相同负载可重跑以修复快捷方式；同版本不同负载会保留原目录并报错。安装器没有新增代码签名，Windows 可能显示未知发布者。

自动化可在独立测试目录运行 `Setup.exe /silent /test-root <现有绝对测试目录>`，版本目录、快捷方式和快捷方式的数据库参数均指向该测试目录。测试后如需清理，仅处理该目录中的合成数据。

Android 预备版本为 `app.shiyi.memory`、`versionCode=12`、`versionName=0.7.0-preview.8`，高于公开旧版的 11。使用现有 `tools/build_android.py` 和原发布密钥库，沿用受控环境的 `SHIYI_STORE_PASSWORD`。当前环境未注入，且仓库没有已配置的独立远端签名工作流。待能使用原签名时，以 `aapt dump badging` 检查包名和版本，并用 `apksigner verify --print-certs` 与公开 Android preview.4 的证书 SHA-256 比较：`f6738dfa9b5fdc20747f09b0615ace47e3da0738e4cee214a2dd5a32c898b22a`。随后用获准的隔离设备验证保留数据的覆盖升级和截屏。签名完成前没有可供升级的 APK。

首尔默认项目的 SMTP 投递及真实跨账号隔离仍待验证。此候选未远端发布。
