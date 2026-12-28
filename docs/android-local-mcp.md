# Android 本机 MCP 验收

## 基线与兼容性修复

公开 `v0.7.0-preview.4` 指向 `3038cdc039b52cefd870d6b1b83a2f23a49dfdb7`。本阶段开始时，Android 源码和构建脚本与主线 `971549f` 一致。原 Android 服务仅监听 `127.0.0.1`、随机端口、路径 `/mcp`。它要求本次启动发放的 Bearer 值。没有服务端会话 ID，不提供 GET 事件流。启动前必须选择手机库或已配对的电脑库。写权限按本次启动选择，停止或重启后需更新连接信息。

先以本机 HTTP 复现 `GET /mcp` 返回 `405` 但缺少 `Allow`。修复后，读完请求头再拒绝该方法，并附 `Allow: POST`。正常工具请求、权限范围和本地存储逻辑沿用原实现。见 [HTTP 405](https://www.rfc-editor.org/rfc/rfc9110.html#name-405-method-not-allowed) 与 [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#streamable-http)。

## 已实测

- JDK 17 启动 Android 的实际 `Engine`。Python MCP SDK 1.30.0 经本机 HTTP 完成 initialize、tools/list、recall 和 remember。缺少或使用旧令牌被拒绝，带 Origin 的请求被拒绝，未配对的电脑库不能启动。只读不列出写工具，隐藏、过期、删除的普通记录不返回。带相同来源及字段的重试返回原 ID，内容冲突拒绝。停止后旧端口不可用，跨 JVM 进程重启后使用新令牌仍能读回旧记录并去重。
- Android 的实际 `TaskStore` 经测试适配器保存到临时文件。旧 stamp 拒绝，重复保存同 ID 仍只有一条，跨 JVM 进程重启后数据仍在，删除任务会移除其条目。MCP 工具列表只含普通记忆工具，长任务仍走应用本地入口。
- 已有 `android/Smoke.java` 通过。新增的 Android 验收 APK 编译与签名验证通过，独立应用 ID 为 `app.shiyi.memory.mcpfixture`。实际 Android 验收尚未运行。
- Windows 上已有 LDPlayer 9.5.37。新建并独立启动了空白测试实例，原有实例保持停止。管理器报告安装命令退出 0，但它针对该实例的 ADB 报 `emulator-5556 not found`，ADB 列表为空。Windows 工具访问 LDPlayer 出现待批准卡片，安装是否落盘及 Android 应用运行均无法确认。测试实例已停止并保留。未变更调试或权限设置，也未装到真实设备。

## 复跑

在仓库根目录，用现有 Python MCP SDK 及供 JVM 使用的 org.json JAR 运行。另需现有 JDK 17、Android API 35、配套构建工具及 ZXing core 3.5.3。验收构建只在临时副本改变应用 ID 和标签并加入验收 instrumentation，使用一次性签名，测试应用不覆盖正式拾忆。正常打包路径不会编译验收类。

```powershell
python -X utf8 tools/check_android_local.py <org.json.jar>
python -X utf8 tools/build_android_fixture.py --platform <android-35> --build-tools <build-tools> --zxing <zxing.jar> --out <fixture.apk>
```

若已有可用的、独立且确认无真实数据的 Android 测试实例，从 `adb devices -l` 取其实际序列号。以下仅用于该测试实例。第一次 instrumentation 应报告 `PASS Android local MCP and TaskStore`，第二次应报告 `PASS Android process restart`。测试首次运行要求合成库为空，并使用实际 MainActivity 调度、回环 Socket 和 Android 本地任务存储。另行点击界面和使用第三方客户端仍需单独验收。

```powershell
adb -s <test-serial> install <fixture.apk>
adb -s <test-serial> shell am instrument -w app.shiyi.memory.mcpfixture/app.shiyi.memory.LocalAcceptance
adb -s <test-serial> shell am force-stop app.shiyi.memory.mcpfixture
adb -s <test-serial> shell am instrument -w -e phase restart app.shiyi.memory.mcpfixture/app.shiyi.memory.LocalAcceptance
```

## dsh-Go 真机最短验收

dsh-Go 公开手册说明 Android 本机引擎可管理 MCP 并测试连接，模型通过独立的渠道配置。项目源码中的新增服务器表单支持 Streamable HTTP、请求头和令牌。手机应选择本机引擎。同一个 `127.0.0.1` 地址从 SSH 或远程引擎访问时指向远程主机。当前未在具体安装版验证明文回环 URL 的实际可达性、引擎是否透传头或模型是否调用工具。 [插件与 MCP](https://github.com/ccch1mneyyy/dsh-Go/blob/main/docs/guide/zh/08-plugins.md) · [模型与渠道](https://github.com/ccch1mneyyy/dsh-Go/blob/main/docs/guide/zh/02-models.md) · [Streamable HTTP 配置源码](https://github.com/ccch1mneyyy/dsh-Go/blob/9a2c6fe1f1323c2e1cf013cd44e453a0ef8190f2/packages/dsh_client/lib/src/mcp_server_draft.dart)

1. 在独立测试手机或测试实例使用新的拾忆库，只添加两条合成记录，一条勾选共享、一条不共享。拾忆的「连接」选手机库并只读启动。
2. 在已有 dsh-Go 的本机引擎添加 Streamable HTTP，粘贴拾忆给出的回环地址及完整 `Authorization: Bearer …` 值。点「测试连接」，核对只出现 `recall`。先在应用内核对连接，不需要新增账号或 API Key。
3. 若已有获准用于合成样本且支持工具调用的模型渠道，查两条记录，确认只返回共享记录。再停止拾忆，确认旧连接不可用。如需验收写入，重新启动并开启写权限，更新地址和令牌，用同一 `source_id` 重试，看拾忆只保留一条。长任务在拾忆内新建一题，重开后确认记录保留。

未安装 dsh-Go 或其他第三方客户端，未连接模型、生产服务或真实记忆库。

## Origin 和测试包复核

带 Origin 的请求一律返回 403，先于 HTTP 方法与令牌判断。无 Origin 的 GET 返回 405 和 Allow: POST，缺失或旧 Bearer 的 POST 返回 401。复跑覆盖带 Origin 的 GET 和 POST，以及拒写、重复写不改变测试库。Python 验收拒绝用 -O 启动。

验收包导出前校验最终包名、instrumentation 目标及签名摘要与本次临时密钥匹配。独立包名用于区分测试库，不构成网络或真实数据的硬隔离。只在空白或确认隔离的设备上运行。

## 截屏验收

安卓版主界面使用系统默认的截屏和录屏行为。设备或工作资料配置的系统策略仍适用。
独立合成测试包启动实际主界面后会检查窗口未设置禁止截屏标志。有获准的测试设备时，在合成主界面使用系统截屏，确认截图包含主界面内容。
