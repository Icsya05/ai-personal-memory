# DeepSeek Harness（DSH）Windows 接入

这是 DSH 的通用 MCP 客户端适配，不是 DeepSeek 官方推荐或拾忆已在其市场上架的说明。已核对 DSH Desktop Web Host 的实际 stdio 工具发现；真实 DSH Desktop V4.1 Flash 已验证带项目名的自然提问能主动调用拾忆并引用证据；缺少项目名时可能漏查。

## 1. 在拾忆生成专属连接

打开 Windows 拾忆 →「AI 连接」→ 新建专属只读连接 → 选择通用 JSON → 复制配置。对一条虚构测试记录开放读取。记住三个值：command（程序路径）、args（数据库路径）、env 里的 MEMORY_TOKEN。

## 2. 准备 DSH 配置

先关闭 DSH 应用，避免正在进行的对话受影响。若使用默认 Desktop profile，通常配置在用户目录的 .dsh/profiles/desktop/cordis.patch.yml。若手动更改了 DSH_HOME 或 profile 名称，以 DSH 实际配置为准。

打开 PowerShell，先建立配置目录（已有目录不会删除内容）：

~~~powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.dsh\profiles\desktop"
notepad "$env:USERPROFILE\.dsh\profiles\desktop\cordis.patch.yml"
~~~

如果文件已有内容，先复制一份作为备份，再将新条目加到其末尾，不要整体覆盖。下列是符合 DSH overlay 的示例，必须把命令、数据库和令牌替换成拾忆刚生成的实际值。YAML 缩进保持原样，路径建议写成正斜杠。

~~~yaml
- insert:
    - id: shiyi-memory
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: shiyi
        transport: stdio
        command: 'C:/Users/YOUR_NAME/AppData/Local/Programs/Shiyi/MemoryMCP.exe'
        args:
          - 'C:/Users/YOUR_NAME/AppData/Local/PersonalMemory/memory.sqlite3'
        env:
          MEMORY_TOKEN: 'PASTE_YOUR_OWN_TOKEN_HERE'
~~~

![DSH 配置值对应示意](images/dsh-config.svg)

如果你使用 DSH CLI，也可以把这段单独保存为 shiyi.cordis.yml，然后通过官方支持的 patch 参数启动 Web Host：

~~~powershell
dsh web --patch "$PWD/shiyi.cordis.yml"
~~~

请在实际文件所在目录执行；没有 dsh 命令时，请先按 DeepSeek 官方指南安装和配置 DSH，而不是安装陌生脚本。

## 3. 检查 DSH 是否真的使用拾忆

重新打开 DSH，在已连接的 Host 中查看 MCP 工具是否发现拾忆。新建聊天，询问「请从记忆库查我之前设置的教程试用代号」。检查工具调用和返回的来源；再新建聊天用自然提问测试是否自动召回。只给一条虚构数据的测试不代表所有情境都能自动调用。

如果连接错误，核对程序目录、数据文件、token、YAML 缩进及当前 Host。真实验收曾出现泛化问法关键词未命中，带项目名称后新对话自动召回成功；不能承诺每次都自动命中。

## 4. 设置自动调用（任意对话按需触发）

DSH 支持个人 Skill，可同时供 Codex 使用，无需每次在聊天里强调拾忆。先创建文件夹，再打开规则文件：

~~~powershell
$dir = "$env:USERPROFILE\.agents\skills\shiyi-personal-memory"
New-Item -ItemType Directory -Force -Path $dir
notepad "$dir\SKILL.md"
~~~

如果窗口里已经有规则，先备份，并仅修改与拾忆有关的段落。新文件可粘贴下方开头，再把 [自动调用与自定义规则](usage-rules.md) 中推荐或手动模式的正文粘贴到下面，保存 UTF-8：

~~~markdown
---
name: shiyi-personal-memory
description: 当用户的个人背景、目标、偏好、历史决定、学习或项目进度与请求有关时，使用已授权的拾忆工具。
---
# 拾忆个人记忆
~~~

重新打开新会话，选包含工具的标准预设。先用虚构记录验收，再按自然语言提问。若不想自动启用，将正文改成手动模式；若彻底停用，在拾忆撤销专用连接。不要在 Skill 中放令牌。

参考：[DSH 官方 Skill 文件规则](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md)；[DeepSeek 官方第三方记忆 MCP 接入指南](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/guide/mcp-memory.md)。

新版正式安装后建议使用固定 MCP 路径；旧版或便携版请直接复制拾忆新生成的连接配置。如果你已有一条有效连接，只需要修改 command 路径，原 args、MEMORY_TOKEN 和授权范围都应保留。
