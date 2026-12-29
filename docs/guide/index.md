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

[打开 GitHub 下载页面](https://github.com/Icsya05/ai-personal-memory/releases) ｜ Word 完整教程随已验正式版本发布

## 请先理解三件事

1. 记忆本地使用不需要账户。云同步是可选的；先使用本地版也可以。
2. 登录密码、独立同步口令、AI 连接令牌是不同的东西。第一次使用云同步时保管好同步口令；它不是邮件密码。
3. 只有你主动给 AI 的权限才生效。阅读权限不等于写入权限；撤销后不能继续读取，但无法收回此前已发送给 AI 的文本。

## 平台状态

本教程面向 0.7.0-preview.8 候选及之后相应版本。该候选尚未公开发布时，只能使用 Releases 已有版本；旧版功能、默认服务器和界面可能不同。Windows 和 Android 的新候选已构建，真实首尔注册与找回、两账号普通记忆/长任务服务器读写隔离已实测；Windows 与 Android 真机同账号双向自动同步、DSH Go 1.7 本机引擎自然语言只读查询均已通过验证；Windows DSH V4.1 Flash 已真实验证自动调用及证据回答（带项目名），泛化问法仍可能漏查。不要把参考配置理解为某个平台官方插件已正式上架。


本轮 0.7.0-preview.8 后续合并候选新增：私人 ChatGPT 接入、普通记忆 16 MiB 协商容量、长任务外部文件链接与按需下载、可信设备恢复码、软件内更新和固定 Windows MCP 路径。候选通过合成测试，正式生产迁移、发布签名与真机验收完成后方可将这部分描述为已上线功能。
