# 其他 AI 客户端与 ChatGPT

## Claude Code 等支持本机 stdio 的客户端

属于标准协议参考，具体 Claude Code 版本及真实对话尚未专项验收。请先从 Windows 拾忆「AI 连接」生成客户端专属只读配置，复制通用 JSON。在支持 MCP 的本机客户端中添加 stdio 服务器，把拾忆生成的 command、args、env 原样填入对应字段。不要将真实令牌提交到项目仓库。

如果 Claude Code 支持本地配置文件，可参考以下结构。不要直接复制示例令牌；优先使用个人本地配置，不把密钥写入共享 .mcp.json。

~~~json
{
  "mcpServers": {
    "shiyi": {
      "command": "C:/Users/YOUR_NAME/AppData/Local/Programs/Shiyi/MemoryMCP.exe",
      "args": [
        "C:/Users/YOUR_NAME/AppData/Local/PersonalMemory/memory.sqlite3"
      ],
      "env": {
        "MEMORY_TOKEN": "PASTE_YOUR_OWN_TOKEN_HERE"
      }
    }
  }
}
~~~

保存配置后重开客户端，用它的 MCP 管理页面检查连接；例如 Claude Code 在真实已安装 CLI 中可运行 claude mcp list，聊天里用 /mcp 核对。若没有合适的 MCP 入口，暂时采用手动分享。参考 [Claude Code MCP 官方文档](https://code.claude.com/docs/en/mcp)。

## ChatGPT 个人付费账号：创建自己的私人拾忆插件（预览）

私人 Sites 插件不需要在公开插件目录上架。适用支持 Sites 的 Plus、Pro 等账户；Free、Go 暂不支持这条创建路线。请在网页端或桌面端建立自己的私人 Site；已安装插件能在哪些客户端使用，取决于所用 ChatGPT 版本与计划。

个人私人 Sites 普通记忆配对与真实 ChatGPT 自动查询、同步后写入回读此前已验收。新版增加长任务与参考资料的独立授权；这两个域已通过隔离端到端验收，实际部署与手机端自然调用仍需按发布说明核对。不承诺所有 ChatGPT 客户端均能自动调用。

1. 在 ChatGPT 打开 Plugins（插件）→ 创建插件或通过 Plugin Creator。使用拾忆官方仓库提供的私人 Site 模板与新建说明，建立自己的 Site。不要将他人的私人 Site 当作自己的连接。
2. 保持 Site 私有，仅本人可访问。由创建者发布并安装所生成的私人插件。模板的服务端配置由创建流程提供：与你拾忆账号相同的受信项目地址、公开 Publishable key 和本站专用的私有加密密钥；绝不输入服务管理密钥、拾忆登录密码或同步口令。
3. 打开自己发布的 Site，复制「私人连接编号」。回到拾忆，进入「账号与同步 → ChatGPT 私人插件」，先确认账号与同步已启用对应资料库，加载记录、输入连接编号。新版默认全部有效普通记忆、读写，以及可用的长任务和参考资料；你可以改成只读，取消任一资料库或选择普通记录子集。
4. 点击「预览所选记忆」，查看普通记忆预览、长任务和参考资料数量与范围；凭证及私密原始属性不属于授权。确认同意后生成一次性配对码。这个码十分钟有效，仅复制到自己的私人 Site 配对框，不要发到聊天里。
5. 回到私人 Site 粘贴配对码并连接。打开新的 ChatGPT 对话，选择 @拾忆，先用无隐私的试用记录测试，再尝试自然提问。
6. 在拾忆中可查看现有连接并随时撤销。正常全库模式包含未来新增的有效记录；三个资料库分别同步并自动刷新，不需要每月重新配对。只选部分普通记忆时，普通授权不会自动新增选择范围。旧连接不自动扩大权限，可以在连接列表单独启用长任务、参考资料。若另一设备修改或删除资料而授权投影尚未更新，工具暂时拒绝读取；等实际同步完成再试。新建或修改长任务、参考资料时，排队（queued）仅表示已接收请求；完成回执（applied）且拾忆界面回读一致，才表示成功。
7. 如当前计划或设备没有插件入口，暂时使用拾忆「交给 AI」的手动分享。不要上传整库或公开 Site 以绕过权限。

### 可复制的私人插件创建指令（预览版）

打开自己的 Plugin Creator 对话，将下面的指令整段复制进去。它应当创建你本人的私有插件，而不是把开发者的私有站点复制给你：

~~~text
请为我的 ChatGPT 账户创建仅我本人访问的私人拾忆 MCP 插件。
使用公开仓库 Icsya05/ai-personal-memory 的
integrations/chatgpt-private/site-template 模板及其 README。
保留这个 Site 自己的 project_id，建立模板所需的 D1 绑定，
启用 MCP 工具能力，不要设为公开，也不要邀请其他访问者。
使用拾忆账号连接的公开 Supabase project URL 和 publishable key，
为本站生成独立随机加密密钥，保存在受保护的环境变量中。
不要读取、要求或传输我的拾忆登录密码、同步口令、恢复码、
服务管理密钥或数据库内容。确认站点仅本人可见并发布私人插件，
告诉我在哪里复制私人连接编号，以及在哪里输入一次性配对码。
~~~

模板源码：[打开 GitHub 私人 Sites 模板](https://github.com/Icsya05/ai-personal-memory/tree/main/integrations/chatgpt-private/site-template)。复制指令后仍需按创建器提示核对访问对象和环境配置。若你的 ChatGPT 版本没有相应入口或无法执行部署，不要声称已安装，先返回官方帮助或继续使用本机 MCP。

参考：[Sites 私人 MCP 插件说明](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites)、[Sites 可用计划](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites)、[自定义 MCP 连接说明](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)。个人私人插件不能直接共享给其他个人账号，官方公开目录仍有相应发布流程。

### 如何确认连接成功
- 新对话先问自己实际有记录的内容，并选择「全部有效普通记忆」时检查新建记录在同步后也能自动查到。
- 使用规则入口生成对应客户端的个人规则，保存到客户端设置。支持自然调用的模型可不使用 @；没有自动调用的模型可主动选择拾忆。
- 在长任务页面真正建立一项试用任务，使用已获权限的 shiyi_task_* 工具查回它；参考资料用 shiyi_reference_search/read 查询全文。不要把普通记忆摘要当作真实长任务。
- 连接页可单独关闭任何附加资料库；撤销整个连接停止远程访问。新资料库与私人 Site 的公开目录上架不是同一回事。

## 其他不支持本机 MCP 的 Chat

手机打开拾忆记录 →「交给 AI」或复制正文 → 检查待发送文字 → 粘贴到 AI 对话。此方式是手动分享，不等于 ChatGPT 自动读写记忆库。对于支持长期个人偏好或 Skill 的客户端，可以配置 [自动调用与自定义规则](usage-rules.md)；没有真实 MCP 连接时，这些规则无法读取记忆。

## macOS、Linux、iOS 等设备

目前发布的原生安装包针对 Windows 和 Android。其他平台如需使用，请等待相应发布或自行按开发者部署说明配置；不要在 macOS/iOS/Linux 直接运行 Windows EXE 或 Android APK，也不要把未验收的配置当作官方支持。

新版正式安装后建议使用固定 MCP 路径；旧版或便携版请直接复制拾忆新生成的连接配置。如果你已有一条有效连接，只需要修改 command 路径，原 args、MEMORY_TOKEN 和授权范围都应保留。
