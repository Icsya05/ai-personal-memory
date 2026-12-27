# Android 长任务接续预览

基线 `971549f`。这条分支只改手机长任务的「交给 AI」。普通记忆的预览、复制、分享和 API 路径沿用原入口。

## 默认内容与送出前检查

- 默认预览取任务名称、目标、最近可用的起点和选择记录的标题、日期、明确作答方式、原作答阶段与卡点。题目正文、资料页、方法和旧做法不自动带入。条件标签缺失或不是明确作答方式时显示未记录。仅看过答案按原阶段显示。
- 用户可编辑预览。勾选后最多附一条更晚的复测，要求同一任务、同一明确知识点和作答方式、独立完成且未记录卡点。限时口试和书面作答分别保留。记录字段是用户自由文本，仍需预览核对。预览加问题合计最多 1200 字符。
- 复制、系统分享和 API 统一带源任务、条目、所用起点、可选复测和数据库 stamp 走本机桥接。原生出口重新检查 stamp、所属任务、日期和归档。无论改动发生在所选记录还是任务库的其他位置，stamp 一旦变化就提示重新预览。已交给系统分享选择器或已开始的 API 请求无法收回。

资料默认不带页内文字或出处。主动勾选「附上当前页节选」后，只追加打开预览时所选页的节选、页码和已记录的出处，并计入同一 1200 字符总额。编辑过预览后切换附加项会提示重新打开预览。原生出口同时校验资料归属、stamp、有效期和所选页。资料或其他自由文本可能包含答案，请发送前核对。

## 合成样本

旧预览会自动带入「标准答案哨兵」「隐去的旧解法」等正文及历史做法。新默认预览如下：

```text
任务：虚构任务
目标：识别哪一步先做
下次起点：先检查分类是否重叠
尝试：分桶题 · 2026-12-10
作答条件：限时口试
作答阶段：提示后完成
当时的卡点：漏了一类
```

明确勾选时另带「独立复测：2026-12-11 · 限时口试 · 分桶题」。2026-12-20 的书面作答与 2026-12-21 的只看答案记录均未作为复测出现。

## 复跑

```powershell
node tests/android_task_handoff.cjs
$jar = (Resolve-Path '<org.json.jar>').Path
$classes = Join-Path $env:TEMP ('shiyi-task-handoff-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $classes | Out-Null
$src = 'android/src/app/shiyi/memory'
javac -encoding UTF-8 -cp $jar -d $classes android/TaskHandoffCheck.java "$src/Engine.java" "$src/Archive.java" "$src/TaskStore.java"
java -cp "$classes;$jar" app.shiyi.memory.TaskHandoffCheck
```

Node 合成用例覆盖字段、条件、日期、看过答案、预算、三种出口的过期编辑阻断及普通记忆路由。JVM 使用实际 TaskStore 验证 stamp、归属、修改、到期和删除。Android 主源码用 SDK 35 编译。未在安卓真机或 WebView 中操作，测试的复制、分享和 API 出口均为模拟，未发送数据。
