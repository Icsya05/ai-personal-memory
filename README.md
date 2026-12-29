# 拾忆 · AI 个人记忆库

**让不同的 AI 在你允许的范围内，共用同一份个人记忆。**

[下载 Windows 安装包](https://github.com/Icsya05/ai-personal-memory/releases/download/v0.6.1/Shiyi-0.6.1-Windows-Setup.exe) · [下载 Android APK](https://github.com/Icsya05/ai-personal-memory/releases/download/v0.6.1/Shiyi-0.6.1-Android.apk) · [版本说明与校验值](https://github.com/Icsya05/ai-personal-memory/releases/tag/v0.6.1)

例如你上次做题只在提示后完成了关键一步。下次换一个 AI，获准连接的助手也能查到这段记录，用你亲手做过的题给提示。你可以随时查看原文、修正记录、删除记忆或撤销授权。

## 📘 第一次使用拾忆？从这里开始

不需要会编程，也不需要先注册云服务器。先安装拾忆、记一条内容，再按自己正在使用的 AI 选择教程。

- [新手入口：如何选择版本和平台](docs/guide/index.md)
- [Windows 下载安装与第一次记录](docs/guide/windows.md)
- [Android 下载安装与手机记忆库](docs/guide/android.md)
- [注册、登录与手机/电脑加密同步](docs/guide/account-sync.md)
- [长任务、资料链接与按需下载](docs/guide/long-tasks.md)
- [Codex 接入教程](docs/guide/codex.md)
- [DeepSeek Harness（DSH）接入教程](docs/guide/dsh.md)
- [DSH Go 安卓接入教程](docs/guide/dsh-go.md)
- [让 AI 自动调用拾忆与自定义调用规则](docs/guide/usage-rules.md)
- [Claude Code、其他 MCP 客户端与 ChatGPT](docs/guide/other-clients.md)
- [常见问题、撤销授权与备份](docs/guide/troubleshooting.md)
- [Word 完整手册](docs/guide/Shiyi-User-Guide.docx)（可下载离线阅读）。
每篇包含实际操作、可复制配置示例、验收步骤和故障排查。教程按当前公开版本更新；未完成真实客户端验收的连接方式会标明预览或参考。


![拾忆桌面版，图中为虚构示例](docs/workspace.png)

### 长任务 · Windows 与 Android 预览

[Windows 与 Android 最新预览版 9](https://github.com/Icsya05/ai-personal-memory/releases/tag/v0.7.0-preview.9) · [长任务使用说明、限制和测试结果](docs/long-tasks.md) · [新版上手教程](docs/guide/index.md)

为备赛或项目保存目标、进度、实际尝试和参考资料。对话按任务编号接续，优先查任务内证据，再补充普通记忆。点「从这题接续」或「从这段接续」可以把对话定位到旧题或讲义页段。任务可复用已有标签，识别部分同义名称。代表题可按知识点、考察能力、使用方法和同型题组合筛选，可查看此前卡点和最近独立完成的日期。预览版 4 支持阶段里程碑、资料版本和有效期、能力变化，以及电脑和安卓间的加密同步。请在两端分别开启「同步长任务」。上方稳定版暂不含长任务。

Windows 预览版 6 在长任务讲解中增加前置知识检索。例如讲泰勒公式时，AI 可以核对近期的高阶导数或阶乘作答。单次讲解仍限制在 1200 个紧凑 JSON 字符内。[查看跨学科测试和限制](benchmarks/prerequisites.md)。

每次讲解默认最多给一组当前知识点作答和一段材料，按线索补充基础、目标和适用偏好。用户卡住或主动要例子时才带旧做法。[查看 32 次本地回答对照](benchmarks/teaching.md)。

### 可选的账号与同步

本地使用无需注册。Windows 和 Android 可以通过自己的 Supabase 项目同步本人记忆。**公开安装包没有预置公共服务器**。项目管理员先按[部署说明](supabase/README.md)建表，获取项目连接码。桌面点「账号与同步」，手机点「连接 → 账号与同步」。注册并验证邮箱，两端使用同一账号和同一独立同步口令。忘记同步口令无法从云端解密。

**忘记登录密码**。项目管理员配置好[重置页](supabase/README.md#找回登录密码)后，在未登录的「账号与同步」填邮箱，点「忘记登录密码？发送重置邮件」。无需输入旧密码、同步口令或同意同步。打开最新邮件，确认是自己申请的，在受信任的拾忆页面填写收件账号邮箱和两次新密码。改好后回到拾忆，用新登录密码和原独立同步口令登录。不要把邮件链接发给别人。

开启后，拾忆打开时自动同步，离线修改会在下次联网打开时合并。普通记忆通道仅同步本人条目、本人历史和删除标记，包括导入的本人摘要。不会同步他人记录、Notion 原文、模型密钥或设备上的 AI 授权。稳定旧版每个账号普通密文上限 4 MiB；preview.9 已部署新版普通记忆容量 16 MiB，独立长任务仍为 4 MiB。建议两端先升级。新装设备请在同步后检查状态和条目。双向删除也会传播，请另外保留备份。

### 0.6.1 · 跨场景找旧经历

连接的 AI 可以根据当前问题，从 15 种常见做法里选择检索线索。例如准备重装软件、担心配置丢失，可以用「保护可回退版本」查到换手机前备份通讯录的经历。拾忆只返回有权限查看的证据。原话和标准线索明显冲突时，类比查询会提醒 AI 自行核对。仍支持用自由短句找其他做法。

[查看自动选线索的实测与失败案例](benchmarks/context.md)。直接搜原话、AI 提炼线索和人工指定做法的结果不同。

### 0.6.0 · 个人档案与联想

在桌面「个人档案」里，可按主题查看当前画像，点击任一摘要能查看和修改原记录。摘要每类只展示近期一条，其他记录在下方列表中。已过期、被替换和非本人的资料不参与画像摘要。

| 目的 | AI 传给拾忆的信息 | 读取规则 |
| --- | --- | --- |
| 找思路相似的经历 | 桌面及安卓 MCP 用 `task=analogy`，同时发送原问题 `query` 和抽象做法 `method` | 从独立的做法字段检索，优先找操作和约束同时相符的旧记录。由 AI 核对原文能否迁移 |
| 更新目标、基础或可用时间 | 同一主题和分类下沿用固定 `fact_key`，如 `profile.target`、`profile.free` | 同标签优先采用最近有效的一条。并行目标用不同标签。历史仍保留，临时变化用 `valid_until` |
| 跨主题参考通用条件 | 仅对明确适用于各主题的背景、时间或限制使用 `profile.global.*` | 讲解或规划有相关证据时才补充。电脑端明确限定主题时不会跨出该主题 |
| 判断旧题是否值得复习 | 同一主题的基础与多次作答共用具体标签，如 `skill.dp`，作答带 `stage` | 依据可见记录返回最近表现、独立完成天数和上次独立完成日期。缺乏独立证据、超过 90 天或最近表现有疑问时提醒核实 |

90 天是提醒阈值，不能证明人已遗忘。旧资料没有标签时保留原状。不同客户端的模型与排序仍有差异。标签的准确性及如何抽象问题由调用的 AI 负责。参见[模拟评测与局限](benchmarks/context.md)。

**可选的容量优化**。默认保持旧版云同步格式。只有所有设备均升级到至少 0.6.0、备份保存妥当后，才建议在「账号与同步」勾选容量不足时允许压缩。仅当普通格式放不下时才切换，切换后旧版无法继续读写。压缩在加密之前完成，压缩前的同步内容上限为 6 MiB，旧版最终密文仍须在 4 MiB 内；preview.9 与新版服务器协商后普通密文上限为 16 MiB。首次切换需要支持压缩的浏览器环境。尚未实现分片或增量上传。

### 恢复与检索规则

- 恢复前先导出当前库并退出同步。确认恢复后，本机库会被替换。再次登录同一账号时，云端有而备份中没有的记录会回到本机。备份里的旧删除标记不会清掉云端仍在使用的版本。
- 如果某条记忆已从云端删除，主动恢复会给它分配新编号。离线旧设备仍遵守原来的删除标记。两边同一编号的内容不同，优先保留云端当前版本，备份版本可在历史里查看。恢复会重新同步本人资料，请先核对备份范围。
- AI 调用 recall 时，讲解用 task=explain，优先取基础、目标、背景与练习。规划用 task=plan，优先取目标、基础、可用时间和限制。用 search_field=method 可以按抽象步骤另查旧经历。返回的内容供 AI 核对和使用。
- Windows 和 Android 的 MCP 写入支持在本人 exercise 记录中填写 stage。为了兼容已有备份和同步格式，作答阶段保存在正文前缀中。仅明确标注的记录会返回阶段。日期和独立作答证据用于排序，不代表当前能力。旧记录不会自动补上阶段。
- 备份文件按平台使用。两个平台之间请通过账号同步。旧版同步仍有 4 MiB 密文上限；preview.9 支持普通记忆 16 MiB，建议两端一起升级。

### 先给记忆库留一份异地副本

支持本机还原和加密文件备份，默认不向网盘发送文件。

| 场景 | Windows | Android |
| --- | --- | --- |
| 刚刚误删 | 左下角「备份与恢复」→「恢复记忆」，选择修改前的还原点 | 「连接」→「手机备份与恢复」→「查看上一个版本」 |
| 保护数据免于设备损坏 | 「异地备份」设置密码后下载副本，或指定已有的网盘同步文件夹、移动硬盘 | 「导出加密副本」后在系统文件选择器中选择外部存储或可用的网盘 |
| 换设备 | 选择 Windows 版导出的文件，输入密码，验证并预览 | 选择 Android 版导出的文件，输入密码，核对记录数 |

**请把加密文件与密码分开保管。** 只留在原设备上的还原点不能防止设备丢失。选用网盘时，请在另一台设备确认文件已上传。密码无法重置。Windows 和安卓的库各自独立，备份文件按原平台恢复。请只导入本人可信的备份。

- Windows 每次打开或内容变更后检查本机版本，保留最近 12 份不同内容的还原点，绑定 Windows 账户。自动备份目录需要主动开启，每个专属目录保留最近 12 份。停止自动备份不清除已导出的文件。外部目录中断时，接回后点「立即备份」。手动导出不受自动保留数量限制。
- Android 在下一次写入前保存上一个非空手机库版本，受本机密钥保护。卸载或清除应用数据会丢失本机记录及还原点。安卓的异地副本需要手动导出。
- 恢复会替换当前库，先导出当前版本。Windows 恢复前须断开手机并撤销 AI 连接。加密副本包含历史、仅本机资料和已导入的 Notion 原文，不含密钥或授权配置。还原时重建关键词索引，向量索引在下次联想检索时重建。安卓恢复后默认关闭记录分享。
- 导出文件使用 PBKDF2-HMAC-SHA256（60 万次）和 AES-256-GCM。Windows 自动备份目录的派生密钥由 Windows DPAPI 保护。Windows 版导出内容上限 32 MiB，安卓版 8 MiB。旧备份可能含有之后删除的记录，彻底清除时还需管理备份和网盘历史版本。

### 手机与电脑怎么连接

1. Windows 10/11 x64 安装后打开「拾忆」。Android 8 及以上安装 APK，建议更新系统 WebView。手机可以独立保存、修改和查询。
2. 两台设备连接同一个可信 Wi-Fi。在电脑点「连接手机」选择授权范围，在手机点「连接」扫码。配对期间保持电脑窗口打开。手机可以查看、检索授权记录，有写权限时可新增。手机库和电脑库分开保存，不自动复制。修改电脑记录请在电脑操作。
3. 使用 [dsh-Go](https://github.com/ccch1mneyyy/dsh-Go) 本地引擎时，在拾忆「连接」中选择记忆库，启动本机 MCP 服务。添加 Streamable HTTP 服务器，复制地址和请求头 `Authorization` 的完整值。手机库只检索勾选共享的有效记忆。进程退出后需重新配置。
4. 使用 ChatGPT 时，打开记录点「交给 AI」，检查发送内容，选择系统分享或复制。也可以自行提供密钥调用 OpenAI 或 DeepSeek API，内容会发送到所选服务商，可能产生费用。

**预览版限制**　未在安卓真机、dsh-Go 客户端或付费 API 上完成验证。ChatGPT 手机 App 暂无自动读写接入。Windows 安装程序未做发行商签名，公开包默认采用关键词检索。建议先用虚构资料试用。手机卸载会清除本机数据。请勿分享配对码、密钥或数据库。

## 工作原理

这是一个本地记忆服务。获准接入的应用可以共享带来源的个人经历。记忆服务负责校验字段、存原文、检索和返回证据状态。接入的 AI 负责理解信息、给出答复，以及决定何时确实需要向用户澄清。本人能检查原文、修改记录、收回共享权限或删除记录。

当前版本提供 SQLite 存储、带权限的 HTTP 接口、按主题和任务查找原文，以及可复跑的虚构档案演示。默认检索使用关键词和应用提交的类别。可选装本地向量模型，用来查措辞不同的经历。应用仍需核对检索证据并生成最终答复。默认仅监听本机回环地址。主动开启手机配对后，会在所选局域网地址临时提供 HTTPS 服务。

## 检索验收顺序

**先查准，再查快。** 改索引、缓存、阈值或排序时，先用同一组留出问题比较结果。确认质量没有退步后，再比较延迟。

1. 验证隔离和时效。未授权、已撤销、已删除、已替换、已过期和他人的记录不得进入主动检索。测一次查询后再更正或撤权，立即重查。
2. 分开记录正确结果排第一、进入前三的比例，以及无依据问题返回空的比例。另查返回列表内是否夹带容易误用的干扰项，尤其注意提示后完成与独立完成的区别。目标排第一不表示其余候选都适用。
3. 同时测明确关键词、换一种说法、跨主题迁移和无答案问题。调参用的样例与最终验收样例分开。真实私人样本只在本机使用。
4. 在相同数据规模、权限范围、模型和硬件下记录冷启动、热查询中位耗时和第 95 百分位耗时。单独报告建索引和更新代价。更快的版本若引入误召回或漏检，不能以速度提升抵消。

## 拾忆桌面预览版

Windows 用户可以安装后打开桌面的「拾忆」，在本机窗口中查看、搜索、编辑和删除记忆。使用时请保留 `_internal` 目录和 `MemoryMCP.exe`。详见[开始试用](开始试用.txt)。

在「AI 连接」里为每个本机 MCP 客户端生成自己的配置。通用 JSON 和 Codex TOML 都包含连接密钥，仅在创建时显示。只读连接有 `recall` 和 `check_evidence` 两个工具，读写连接还可以用 `remember` 保存原话和明确更新自己写入的事实。调用方负责理解内容、选择工具、核对证据和回答。输入文字可直接筛选。按回车或点「联想搜索」可在全部有效本人记录中检索。安装本机模型后，桌面联想搜索和 MCP 的 `recall` 自动使用混合检索。没有模型时用关键词。

默认范围包括指定给该连接及其自己写入的有效本人记忆。手写的内容可以在编辑页逐条勾选分享。可另选「全部有效的本人记忆」来覆盖当前和之后新增的记录。连接列表显示上一次成功调用的类型和时间，不在状态中保存查询内容。撤销会阻止该连接的后续调用。已传给客户端的内容需由对应客户端处理。

默认数据库位于 `%LOCALAPPDATA%\PersonalMemory\memory.sqlite3`。桌面管理页只监听本机，使用每次启动生成的临时凭证。客户端通过 stdio 启动独立的 MCP 进程，窗口关闭后仍然可以读写同一数据库。数据库没有额外加密。请仅在可信的本机账户下使用。桌面版和以下 HTTP 服务有各自的授权设置，建议分别使用独立的数据库。

### 从源码运行和打包

用 Python 3.12 在项目根目录执行。仅运行下方的 HTTP 服务时无需安装桌面接入依赖。

```powershell
python -m pip install -r requirements-workspace.txt
python -X utf8 -m personal_memory.workspace
python -X utf8 -m unittest discover -s tests -v
```

Windows 打包及解压后验证需要本机有 Edge。脚本在临时目录使用虚构记录生成两种格式的配置，检查 MCP 写入、界面修改、再次查询、撤销、删除和退出。不会修改已有的 AI 客户端配置。

```powershell
python -m pip install pyinstaller==6.22.3 playwright
python -m PyInstaller workspace.spec
python -X utf8 tools/pack_windows.py dist/PersonalMemory dist/PersonalMemory.zip
python -X utf8 tools/check_windows.py dist/PersonalMemory.zip
```

打包支持本机模型的版本时，先安装 `requirements-semantic.txt` 的依赖并在运行 PyInstaller 前设置 `$env:MEMORY_BUILD_EMBEDDINGS = "1"`。模型另行放在程序目录的 `models/e5-small/` 下，文件名为 `model.onnx` 和 `tokenizer.json`。可以在验证命令的压缩包参数后追加模型目录，程序会在临时目录复查混合检索。向量索引初次检索时在本机建立，更新原文后会重新生成相关向量。

### 一次性导入 Notion 个人记录

从 Notion 选择核对过的有效记录，整理为 UTF-8 JSON 数组。每个页面只对应一条本人记录，必填 `url`、`topic`、`text` 和 `occurred_on`。链接格式为 `https://app.notion.com/p/` 后跟 32 位小写十六进制页面 ID。可选 `kind`、`method` 和 `valid_until`。保留证据日期、适用范围和获得过的提示。不要把第三方资料或知识讲义当作本人事实导入。请在仓库外准备文件。

```powershell
python -X utf8 -m personal_memory.notion_import "$env:TEMP/reviewed.json" --db "$env:LOCALAPPDATA/PersonalMemory/memory.sqlite3"
```

导入器不连接 Notion。整批在一个事务中写入，以页面链接去重，跳过已有或已删除的来源，保留本机更正。导入时不指定任何额外阅读者。如果已授权某个客户端检索全部本人记录，导入器会先停止，确认可见范围后可以显式加 `--allow-shared`。以后新增的全范围连接也能查到符合条件的记录。界面中可按「Notion 导入」筛选并打开原页。没有双向同步。

## 运行演示

需要 Python 3.7 或以上，建议使用仍在维护的 Python 版本。演示使用标准库，启动临时服务，创建四份虚构档案，用两个独立应用身份写入和检索，随后验证一处更正和删除。

```powershell
python -X utf8 -m personal_memory.demo
python -m unittest discover -s tests -v
```

## 启动自己的服务

复制 `clients.example.json` 为 `clients.json`。将三个示例键替换为不同的随机令牌，令牌生成命令为 `python -c "import secrets; print(secrets.token_urlsafe(32))"`。三个应用同属 `local` 用户，`notes` 可写，`tutor` 只读，`owner` 管理记录。设置或修改身份后重启服务。

```powershell
python -m personal_memory.api --db memory.sqlite3 --clients clients.json
```

在另一终端把该应用的令牌设为 `MEMORY_TOKEN` 环境变量，使用 PowerShell 发送结构化 JSON。下面使用虚构资料。

```powershell
$memoryHeaders = @{ Authorization = "Bearer $env:MEMORY_TOKEN" }
$observation = @{
    source_id = "practice-1"
    subject = "self"
    text = "上次写对了普通二分查找，重复值仍需提示。"
    topic = "二分查找"
    kind = "skill"
    occurred_on = "2026-12-08"
    readers = @("tutor")
} | ConvertTo-Json -Compress
Invoke-RestMethod http://127.0.0.1:8765/memories -Method Post -Headers $memoryHeaders -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($observation))
```

切换为 `tutor` 的令牌后，查询同一个主题。

```powershell
$memoryHeaders = @{ Authorization = "Bearer $env:MEMORY_TOKEN" }
$recall = @{ query = "这题从哪一步讲？"; topic = "二分查找"; task = "explain" } | ConvertTo-Json -Compress
Invoke-RestMethod http://127.0.0.1:8765/search -Method Post -Headers $memoryHeaders -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($recall))
```

也可以用 `python -X utf8 -m personal_memory.client --help` 查看命令行客户端用法。

## 接口

每个请求使用 `Authorization: Bearer <令牌>`。用户归属与应用身份由服务配置决定。请使用应用自己的稳定来源编号。重试时保持原来的写入字段（包括主题名或编号的传法），服务会返回已有的记录。`method` 作为派生的检索提示，可以在重试时传入不同表述，已保存的做法以首次写入为准，之后由本人通过 `PATCH` 更正。

| 操作 | 接口 | 行为 |
| --- | --- | --- |
| 写入行动或原话 | `POST /memories` | 必填 `source_id`、`text`、`subject`、`occurred_on`，并提供 `topic` 或 `topic_id`。可选 `readers`、`kind`、`valid_until`、`fact_key`、`replaces`、`method`。默认只向写入应用及本人可见。 |
| 按当前需要找证据 | `POST /search` | 必填 `query`。可选 `topic` 或 `topic_id`，还可指定 `limit`、`task` 和 `search_field`。任务支持 `general`、`explain` 和 `plan`。结果含原文、应用、来源编号和命中原因。 |
| 查回原文 | `GET /memories/{id}` | 按访问范围返回原文或 404。 |
| 查看个人记录 | `GET /memories` | 仅本人。可看到已到期的历史记录。 |
| 更正或撤回共享 | `PATCH /memories/{id}` | 仅本人。发送当前 `version` 与要修改的字段，可将 `readers` 设为空。 |
| 删除 | `DELETE /memories/{id}` | 仅本人。发送当前 `version`。服务清除在线内容，保留内部来源标识来阻止重试恢复已删记录。 |

`subject` 是记录所描述的主体，取 `self`、`other` 或 `assistant`。只有本人相关记录进入当前的主动检索。`kind` 支持 `skill`、`goal`、`time`、`constraint`、`experience`、`decision`、`preference` 和 `unclassified`。学习或计划所需类别缺失时，系统也会返回主题匹配、尚未归类的原文供应用检查。时间字段用 `YYYY-MM-DD`。设定 `valid_until` 的记录到期后会退出搜索，获准应用仍可凭编号查看历史原文。需要永久撤回该条记录的共享时，请更新其 `readers`。

分类尚未确定时，可以省略 `kind`，服务会按 `unclassified` 保存。如果原话只给了大致时间，应用可以保留原话并省略具体事实标签。记录本身的 `occurred_on` 仍需使用可确认的日期，例如用户作出这条陈述的日期。

读写参数有格式问题时，服务把 `issue.code` 和 `issue.fields` 随 HTTP 400 返回给调用方。例如记录缺少 `occurred_on` 时返回 `{"code":"required_field","fields":["occurred_on"]}`，日期格式错误时返回 `invalid_date`。应用可结合本轮上下文或自己的配置修正请求再提交。查询结果用 `evidence` 或 `available`、`missing`、`ambiguous` 状态及对应原文返回。是否需要向用户澄清，由接入 AI 根据这些信息和当前任务决定。

演示模拟了大三学生提到“空表跑崩了”但未被归类为能力证据的情形。真实试用还需验证回答质量，以及对没有答案的请求能否稳妥处理。运行时的数据库、令牌和真实档案应保留在个人环境中，备份和导出副本由本人管理。

## 多个应用共用主题

类别回答“这是什么信息”，例如目标、偏好或能力。主题回答“它说的是哪件事”，例如「汇报练习」。两者可以一起帮应用缩小查找范围。同一个主题可以包含多种类别。

1. 本人用 `POST /topics` 提交 `{"name":"汇报练习"}`，获得稳定的 `id`。旧库会为已有主题自动补编号，按名称写入新主题时也会分配编号。
2. 本人用 `POST /topics/{id}/aliases` 提交 `{"name":"路演排练"}`。接入应用按「汇报练习」、「路演排练」或共享的 `topic_id` 写入和查找时，都使用同一个主题。查询限定主题后，服务仍按原来的共享授权和时效条件选出证据。
3. 本人可以通过 `GET /topics` 查看主题和别名，通过 `DELETE /topics/{id}/aliases` 提交指定别名并撤销它。若该名称已属于另一个主题，新增别名返回 `409`。要清理主题名称和编号，应先移走或删除该主题下现存的记录，再使用 `DELETE /topics/{id}`。

查询省略主题时，可以跨主题查找。关键词和混合查询还会识别查询原文中完整出现的已登记主题名或别名。

如果两个应用已经各自建过主题，可以先用 `PATCH /memories/{id}` 把记录改到选定的主题编号，再删除空主题并登记它原来的名字为别名。

## 哪条偏好现在有效

在同一个主题下新增「我喜欢红茶」，再新增「我现在不喜欢红茶了」。打开「历史记忆」可以找到第一条。当前检索只返回第二条，其他饮品偏好继续保留。

| 情况 | 处理 |
| --- | --- |
| 本人明确改变长期喜好 | 同主题、同一具体标签按发生日期更新。不同来源同日写入时采用后写入的版本。重发同一来源编号不会产生新版本。 |
| 补录旧事 | 使用实际发生日期。早于现有长期偏好的记录保留在历史里。 |
| 一段时间内例外 | 用相同标签并填 `valid_until`，有效期含当天。过期后可再次使用长期偏好。 |
| 给别人买、仅这次需要 | 选择 `subject=other` 或用 `kind=experience` 记录一次性经历。 |
| 各应用权限不同 | 只在各自可读范围内选最新记录。一个应用不能改写另一个应用的原记录，权限变化后可见结果会变化。 |

接入 AI 应先查现有记录，为同一项本人偏好复用 `kind=preference`、主题和 `fact_key`。标签描述对象和场景，如 `drink.work.coffee`，不要把喜欢或讨厌写进标签名。不同对象和不同场景应分开保存。未提供标签时仅对少量明确的中文喜好句式做精确对象匹配。带标签与未带标签的记录不会任意合并。语义相似度只参与检索。日期精度为天。

升级时请先退出旧版。已有 MCP 配置的程序路径如包含旧版本号，请改为 `0.6.1` 并重新加载。Android 请直接覆盖安装。

## 明确更新一项个人事实

用户明确更新了一项事实时，接入应用可以在 `POST /memories` 写入新原话，同时通过 `replaces` 提供旧记录的 `id` 和 `version`，例如 `{"replaces":{"id":"旧记录编号","version":1}}`。新旧记录须是同一主题、同一个 `fact_key`，并且都描述本人。应用只能替换自己写入的记录，本人可以更新自己名下的记录。

新记录写入成功后，旧记录会标为 `superseded: true` 并退出主动检索和证据检查。获准者仍可以按编号查看旧原文。新记录按本次提交的 `readers` 授权。旧记录已经被替换或版本变化时，接口返回 `409`，便于应用重新读取后核对。已经到期的记录作为普通历史材料写入。删除新版后，旧版仍保留历史状态。

对于普通事实，如果无法确认两条记录是否存在替换关系，可以保留各自的原始证据。证据检查会把并存的不同原文标为 `ambiguous`，交给接入 AI 结合上下文处理。

## 跨场景按做法找旧经历

接入 AI 可以在写入原话时附一条可选的 `method`，用最多 300 字记录原话里的做法。例如原话是「给两个人试穿后改好袖口，才做齐三十套」，应用可提炼成「先小批试做，修正问题后再扩大」。服务分别为原话和做法建立索引。修改原话时可以同时更新 `method`，省略它则清除旧做法。

查找可以迁移的经验时，应用把这次的问题改写成想找的做法，例如 `{"query":"如何先用少量数据验证转换，再扩大范围","search_field":"method","strategy":"semantic"}`。配置本地向量模型后，`semantic` 可以找措辞不同的做法。`keyword` 可以查做法里的关键词，也可用 `hybrid` 合并这两种结果。省略 `search_field` 时，查询照常匹配主题和原话。

结果含原话、做法和来源。权限、时效和历史版本规则同时适用。做法由接入 AI 提交，候选是否真能迁移仍要回到原话核对。可选接入示例会在提取做法时要求附上能对照的原句片段。[跨场景检索对照结果](benchmarks/README.md#跨场景按做法检索)

## 可选的本地向量召回

向量模型在本机 CPU 上运行。本节使用 Python 3.12 测试，基础服务继续支持前面的 Python 版本。

```powershell
python -m pip install -r requirements-semantic.txt
New-Item -ItemType Directory -Force models/e5-small
curl.exe -fL "https://huggingface.co/intfloat/multilingual-e5-small/resolve/main/onnx/model_qint8_avx512_vnni.onnx" -o models/e5-small/model.onnx
curl.exe -fL "https://huggingface.co/intfloat/multilingual-e5-small/resolve/main/onnx/tokenizer.json" -o models/e5-small/tokenizer.json
python -m personal_memory.api --db memory.sqlite3 --clients clients.json --embedding-dir models/e5-small
python -X utf8 -m personal_memory.compare_retrieval models/e5-small
```

`POST /search` 的 `strategy` 可设为 `keyword`、`semantic` 或 `hybrid`。省略时采用 `keyword`。显式启用语义检索需要加载模型。向量仅比较已授权、未过期并符合指定主题的本人记录，返回的是待核对的候选原文。加载模型时会为旧档案补生成一次向量，写入和修改原话时会更新向量。查询只编码新问题，在 SQLite 内按距离取候选。语义查询仍会精确比较符合权限和主题条件的向量，耗时会随候选数量增加。

用本仓库的 12 条虚构记录测试了 8 个应找回、4 个应返回空的请求。前 3 条候选的命中数从关键词的 1/8 增至向量和混合的 7/8。阈值 0.87 时三种方式都只有 3/4 次正确返回空，漏掉的正例是从观景台逐边处理联想到字母计数。阈值降到 0.83 时向量方法的 4 个空题全部返回了候选，阈值升到 0.89 时又只找回 3/8 个正例。这是探索样本，阈值需要独立样本复查。模型输入格式见 [multilingual-e5-small 模型资料](https://huggingface.co/intfloat/multilingual-e5-small)。

附带演示人工补充“旧经历采用的方法”和“新任务在找什么办法”。同一条观景台记忆在 12 条候选中由第 7 位升到第 1 位。此处人工事先知道对应关系，结果只说明值得验证自动提炼与查询改写。

另有[含相似干扰记录的留出测试](benchmarks/README.md)，比较已知归属、时效及语义重排对证据选择的影响。

## 检查答案需要的证据

应用可以先搜索可能有关的原文，再用 `POST /coverage` 检查具体信息是否齐全。传入 `topic`（主题名或登记过的别名）或 `topic_id`，接口在该主题内检查获准、未过期的本人记录。例如 `自住房` 和 `父母家` 使用各自的主题。

- 写入可附带 `fact_key`。它应代表一条具体信息，使用小写字母、数字和分隔符，例如 `electricity.paid_until`。是否打这个标签取决于原文是否实际提供了该信息。仅讨论过账单的记录可以照常写入。
- 查询缴费日期时，可提交 `{"topic":"自住房","required_facts":["electricity.paid_until"]}`。排练习计划时，可提交 `{"topic":"社区值班","required_kinds":["goal","time"]}`。两类要求也可一起提交，总数不超过 12 项。
- 每项返回 `available`、`missing` 或 `ambiguous`，并附匹配数量和最多三条不同原文。具体事实的多条文本不同会保守标为 `ambiguous`。这种处理也可能把措辞不同、实际相同的说法交给应用核对。所有要求都为 `available` 时，`complete` 才为真。
- `available` 表示找到了带对应标签的证据。应用仍须核对原文和实际内容。当前标签和查询条件由接入方提供。

运行 `python -X utf8 -m benchmarks.check_coverage` 可复查八道先前设计的留出题，涵盖缴费日期、课程基础、练习时间、更正和未知信息。

预算复盘题另外比较了宽泛的“经历”类别和具体的“上次预算被退回的原因”。宽泛查询会带回差旅报销记录。需要回答具体事实时，应传具体要求。

## 可选的接入示例

下面的命令运行一个独立的示例客户端，用于验证接入 AI 如何向记忆服务提交原话、查找证据并使用结果。记忆服务可单独运行，接入时只需调用上面的 HTTP 接口。示例使用 [llama.cpp 的本地服务](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)和 [Qwen3 4B Instruct 的 GGUF 量化版](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF)。模型文件与数据库都留在本机。

```powershell
llama-server --model models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --host 127.0.0.1 --port 8080 --ctx-size 4096 --alias local
python -m personal_memory.api --db memory.sqlite3 --clients clients.json
```

两个进程分别在终端运行。自用真实资料时，可给 llama-server 配置 API 令牌并为客户端设置 `MEMORY_MODEL_TOKEN`。准备好 `MEMORY_TOKEN` 后，可在第三个终端用同一个主题连续对话。默认聊天只读取记忆。使用有写入权限的令牌并指定 `--save-observations`，聊天时会选择性保存用户自己的陈述。

```powershell
python -X utf8 -m personal_memory.assistant chat --topic 值班交接练习
python -X utf8 -m personal_memory.assistant chat --topic 值班交接练习 --save-observations --share-with tutor
```

单独留一条经历也可以用 `remember`，另一款接入应用用 `ask`。两款应用可以各用自己的 `--topic` 名称，同时传同一个 `--topic-id`，并按权限分享记录。查询结构化个人事实时，可用一个小 JSON 文件定义这个主题下共用的标签，如 `{"electricity.paid_until":"本人出租房电费已经缴到的日期"}`，两个客户端都传 `--facts <文件>`。具体对话的原文和查询无需人工标注。聊天使用最近四轮对话作为当前线索。

自动写入保存模型选中的可核对原话，也会保留模型给出的类别和可选事实标签。目前更正与删除由本人经管理接口完成。属于同一具体事实的多条不同记录会提示核对。

模型给出的具体事实标签超出接入应用的配置时，会丢弃该标签，已通过检查的原话和类别仍可保存。

聊天启动时会显示本次是否开启保存。平时只显示回答。输入 `/sources` 可查看上一条回答所用的记忆原文和编号。自动保存连续中断时只提醒一次，仍继续尝试回答当前问题。

运行端到端对照：

```powershell
python -X utf8 -m benchmarks.dialogue --trace --baseline
```

该命令使用临时数据库，两个独立的虚构应用分别记录经历与查询。有独立留出案例可用 `--suite holdout` 运行。对照模式让同一个模型再回答一遍，但只给当前问题。基准用预先写下的关键证据和有限的文本条件计分，具体回答可从输出中人工复核。

语义模式可以另跑跨场景案例。模型先生成查询，找到候选后需摘出支持做法和结果的原文，才会把这段经历交给回答模型。

```powershell
python -X utf8 -m benchmarks.analogy_dialogue models/e5-small
```

明确的个人事实优先展示原话。缺少值的表达仍可作为经历保存。计划可以把同一原句用于多个类别，例如一条原话同时提到可用时段与设备限制。出现原始证据中没有的具体日历日期时，助手会移除附在星期后的日期，或提醒先核对日期。
