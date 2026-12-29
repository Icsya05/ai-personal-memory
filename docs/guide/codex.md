# Windows Codex：通过本机 MCP 使用拾忆

MCP 就是 AI 与拾忆交换信息的接口。你不用写程序，只需保存自己生成的一段配置。前提：本机 Windows 拾忆已安装，Codex 能在同一台 Windows 电脑执行本地工具。

## 1. 从拾忆复制配置

1. 打开拾忆，左下角点击「AI 连接」。
2. 为 Codex 新建专属连接。建议先授权只读；测试成功后再按需要开放写入。
3. 对需要读的本人记录勾选共享，或明确选择全部有效本人记忆。
4. 在配置格式中选择 Codex TOML，复制生成的整段。里面包含你自己的实际程序目录、数据库路径和专属令牌。

![Windows AI 连接入口](images/windows-entry.svg)

不要把生成的配置提交到 GitHub 或发给陌生人。

## 2. 打开 Codex 配置文件

在 Windows 开始菜单搜索 PowerShell 并打开，复制这一行再回车：

~~~powershell
notepad "$env:USERPROFILE\.codex\config.toml"
~~~

没有该文件时，先从 Codex 设置的 MCP 配置入口打开或初始化它。若只想为某个已信任项目配置，可按 Codex 当前官方说明使用项目本地配置；不要把含令牌的配置放到可提交的项目文件里。保留其他配置，粘贴拾忆生成的段落到文件末尾，保存。示例仅显示结构；实际请复制拾忆界面生成的值：

~~~toml
[mcp_servers.shiyi]
command = "C:/Users/YOUR_NAME/AppData/Local/Programs/Shiyi/MemoryMCP.exe"
args = ["C:/Users/YOUR_NAME/AppData/Local/PersonalMemory/memory.sqlite3"]
env = { MEMORY_TOKEN = "PASTE_YOUR_OWN_TOKEN_HERE" }
~~~

不要把示例路径或示例令牌原样粘贴。也不要覆盖已有同名配置块。

## 3. 重新启动 Codex 并检查

如使用 CLI，可执行：

~~~powershell
codex mcp list
~~~

在客户端的 MCP 列表中找拾忆连接；开启新对话，先发送「请查一下拾忆中我之前存的教程试用代号」。应返回你自己刚才保存的虚构记录。然后另开新聊天，自然询问「我之前给教程试用设置的代号是什么？」看工具是否真的被调用。两种测试分别说明显式可达和自动调用，不能混为一谈。

只读连接应只提供读工具（例如 recall、check_evidence）；开写权限时才可以让 AI 记录。可在拾忆「AI 连接」核对最近调用，必要时撤销。

## 4. 怎么让 AI 知道什么时候查

在自己的用户级指令中粘贴 [自动调用与自定义规则](usage-rules.md)，不要覆盖其他要求。也可以创建一个 Codex 和 DSH 都可读取的 Skill：按 [DSH 教程的创建步骤](dsh.md) 把规则保存在个人 .agents/skills 目录。项目内部也能使用 AGENTS.md，但不要将个人隐私、密钥或账号连接令牌加入共享仓库。
使用官方配置说明：[OpenAI Codex 基础配置](https://developers.openai.com/zh-Hans/docs/config-file/config-basic)。远程云端 Codex 不会自动访问个人电脑的本机可执行文件；要使用本机执行环境。

新版正式安装后建议使用固定 MCP 路径；旧版或便携版请直接复制拾忆新生成的连接配置。如果你已有一条有效连接，只需要修改 command 路径，原 args、MEMORY_TOKEN 和授权范围都应保留。
