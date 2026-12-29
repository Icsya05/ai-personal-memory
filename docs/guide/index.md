# 拾忆新手教程

拾忆是一个独立的个人记忆库。平时记下目标、偏好、学习、生活、工作、项目或参考资料；以后获准的 AI 可以查到这些记录。你可以修改、删除、备份，并控制哪些 AI 能看见哪些记录。

**先选择你正在使用的设备，不要一次配置所有平台。**

| 我想做什么 | 点这里 |
| --- | --- |
| 在 Windows 电脑保存、查找个人记忆 | [Windows 安装与入门](windows.md) |
| 在 Android 手机上使用 | [Android 安装与入门](android.md) |
| 电脑和手机共用账号与记忆 | [账号与同步](account-sync.md) |
| 保存长任务、按需下载教材与资料 | [长任务与资料](long-tasks.md) |
| 在 Windows Codex 里读取拾忆 | [Codex](codex.md) |
| 在 Windows DeepSeek Harness 中使用拾忆 | [DSH](dsh.md) |
| 在 Android DSH Go 本机引擎中使用拾忆 | [DSH Go](dsh-go.md) |
| 配置 AI 什么时候自动查与记 | [自动调用与自定义规则](usage-rules.md) |
| Claude Code、ChatGPT 或其他客户端 | [其他客户端](other-clients.md) |
| 有错误或需要恢复 | [常见问题](troubleshooting.md) |

[打开 GitHub 下载页面](https://github.com/Icsya05/ai-personal-memory/releases) ｜ [下载 Word 完整教程](Shiyi-User-Guide.docx)

## 请先理解三件事

1. 记忆本地使用不需要账户。云同步是可选的；先使用本地版也可以。
2. 登录密码、独立同步口令、AI 连接令牌是不同的东西。第一次使用云同步时保管好同步口令；它不是邮件密码。
3. 只有你主动给 AI 的权限才生效。阅读权限不等于写入权限；撤销后不能继续读取，但无法收回此前已发送给 AI 的文本。

## 平台状态

本教程面向 0.7.0-preview.9 预览版。Windows 和 Android 的新包均按预览版发布；旧版功能、默认服务器和界面可能不同。实际注册、找回、两端同账号双向自动同步已通过此前实测；DSH Desktop 与 DSH Go 的自然语言只读检索已通过实测。不同模型、问法和平台的自动调用表现可能不同，未验收的平台明确标记为参考。


preview.9 新增：普通记忆 16 MiB 协商容量（生产服务已部署，真实合成测试账号完成精确 16 MiB 上传、下载和两账号隔离验证），长任务外部文件链接与按需下载、可信设备恢复码、软件内签名更新和固定 Windows MCP 路径。私人 ChatGPT 连接站点与 MCP 已实测部署、未配对时拒绝读取；完整配对和移动端最终验收仍需确认。Windows 与 Android 新安装包已核对签名配置，首次升级旧版本可能需要手动安装。预览版不等于正式公共 ChatGPT 应用已上架。
