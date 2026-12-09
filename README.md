# AI 个人记忆库

这是一个本地记忆服务。获准接入的应用可以共享带来源的个人经历。本人能检查原文、修改记录、收回共享权限或删除记录。

当前版本提供 SQLite 存储、带权限的 HTTP 接口、按主题和任务查找原文，以及可复跑的虚构档案演示。检索采用关键词与应用提交的类别。资料归纳、向量检索和生成最终答复属于后续工作。服务仅监听本机回环地址。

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

每个请求使用 `Authorization: Bearer <令牌>`。用户归属与应用身份由服务配置决定。请使用应用自己的稳定来源编号，重复提交同一来源和内容会返回已有的记录。

| 操作 | 接口 | 行为 |
| --- | --- | --- |
| 写入行动或原话 | `POST /memories` | 必填 `source_id`、`text`、`topic`、`subject`、`occurred_on`。可选 `readers`、`kind`、`valid_until`。默认只向写入应用及本人可见。 |
| 按当前需要找证据 | `POST /search` | 必填 `query`。可选 `topic`、`limit` 和 `task`。任务支持 `general`、`explain` 和 `plan`。结果含原文、应用、来源编号和命中原因。 |
| 查回原文 | `GET /memories/{id}` | 按访问范围返回原文或 404。 |
| 查看个人记录 | `GET /memories` | 仅本人。可看到已到期的历史记录。 |
| 更正或撤回共享 | `PATCH /memories/{id}` | 仅本人。发送当前 `version` 与要修改的字段，可将 `readers` 设为空。 |
| 删除 | `DELETE /memories/{id}` | 仅本人。发送当前 `version`。服务清除在线内容，保留内部来源标识来阻止重试恢复已删记录。 |

`subject` 是记录所描述的主体，取 `self`、`other` 或 `assistant`。只有本人相关记录进入当前的主动检索。`kind` 支持 `skill`、`goal`、`time`、`constraint`、`experience`、`decision`、`preference` 和 `unclassified`。学习或计划所需类别缺失时，系统也会返回主题匹配、尚未归类的原文供应用检查。时间字段用 `YYYY-MM-DD`。设定 `valid_until` 的记录到期后会退出搜索，获准应用仍可凭编号查看历史原文。需要永久撤回该条记录的共享时，请更新其 `readers`。

演示模拟了大三学生提到“空表跑崩了”但未被归类为能力证据的情形。真实试用需要进一步比较词面搜索、语义召回和模型生成质量。运行时的数据库、令牌和真实档案应保留在个人环境中，备份和导出副本由本人管理。
