# 长任务本机资料目录：Android 后续实现与验证

2026-12-31。候选代码，未部署。目标：如用户要求，任务与本机资料目录关联，AI直接读取已登记资料；换设备后按同步的公开下载地址和版本/校验值补齐，不传整本文件，不把普通记忆容量当文件盘。

## 当前实际代码和本轮发现

Windows/桌面候选基础 4511a390a3d3e3f54b74cbbc5bcefcbb89ebb08b；本轮 c717f0b 修复2个真实可复现竞态：
1. 文件列表先读 manifest 后查文件存在性，如果查文件期间删除或替换 manifest，曾返回已经被移除的条目。真实 SQLite fixture 先失败后通过；现在返回前在同一 SQLite 读事务重新核对 task run、当前有序页（含下一条）及目录绑定 generation。
2. 下载功能命中已有文件后做校验，如果这段时间改绑目录，曾报告旧目录的文件已存在；先失败后通过，现在成功回执前重新核对 manifest 和 generation。
验证：8个本机资料测试（含真实 MCP stdio）、3个资料路由、5个下载链接安全、19个长任务测试全部通过。云端 Python pypdf 6.21.4，仅在这项验收中使用；正式依赖 requirements-workspace.txt 声明 pypdf 7.4.2；原 Windows 原生文件句柄仍需真机。

## Android 现有接入位置（真实源码核对）

- `android/src/app/shiyi/memory/MainActivity.java` 已有 JS Bridge、系统文档选择器和独立 filePool。现 ACTION_OPEN_DOCUMENT 用于备份，onActivityResult 分派归档和单文件导出。新增一种单独的 ACTION_OPEN_DOCUMENT_TREE，不能复用密码流程。
- `TaskStore.java` 任务按 stamp/rows/CAS；materialReference 接收 task_id、id、stamp、updated_at，重新核对任务和资料对应。新版文件目录应沿用此稳定标识及加密的任务 manifest，不改变旧任务数据格式。不把 URI 作为 source。
- `Engine.java` 的 Android MCP 已按 taskAccess/desktop/writable 分派，基础版的 task_open/task_milestones 只返回进度和里程碑；关联候选另有 task_recall，仍无 task_files/task_read。合并时新增两个 read-only 工具（支持读授权）并始终与原 taskAccess、绑定和条目当前版本核对。不要用 webview 直接读任意路径。通过现有启动 MCP 的 DSH Go 入口验证，JVM fixture不能代替 Android 设备文件提供程序。
- 正式私人 Site 的 task_v1 写入只支持 create/update/progress/milestone，不允许登记任意文件。维持这个边界：AI 可读用户登记的文件，不能通过“写记忆”或构造 manifest 猜测用户目录里的文件名。远端 GPT 访问链接和同步提取正文，而不是关机设备本地 URI。

## Android 设计与验收要求

1. 明确选择专用目录并保存其 content:// tree URI 的持久权限（按系统实际授予的读/写权限保存）；同一任务设备本地加密保存 URI、generation，不云同步、不写普通记忆、不放备份或 MCP 返回。选取取消、provider 失效、重装、离线或撤权均可恢复到未绑定/不可用，绝不清除任务记录。
2. 只枚举已登记文件名的一层直接子文档，匹配唯一显示名，不用路径拼接或递归扫描。文档提供者若返回重复名、目录、虚拟文档、不可读取对象、无有效 URI 或不可信尺寸，失败关闭；限制文件字节、文本输出和页段。对 provider 未知 size 采取实际流式限额，读完后核对 SHA256（若已登记），不记录正文到同步。
3. 读取方法在 I/O 前后核对真实任务、task stamp/updated_at、绑定 generation 和授权；异步撤销、删除、过期、重绑或改版不得把旧结果返回 AI。列表同样重查新版页，不能只判绑定还在。
4. PDF/DOCX 文本提取须明确所用库与 Android 打包兼容；ZIP 仅读 word/document.xml、成员数/解压字符边界、禁 DOCTYPE/ENTITY，不执行、不解压其他成员。PDF 构造少量恶意/超大压缩样例验证内存和超时，失败时保留文件并提示；不能声称扫描件自动 OCR。可分阶段先实做 TXT/MD + DOCX、不能支持的 PDF 明确未实现，不假称 Android 已全部支持。读取上限应有界且易理解，下载大文件并不代表一定能提取大文件。
5. 下载沿用实际 MaterialProvider 的 public HTTPS、逐跳 DNS/IP/TLS、安全缓存机制。只在用户请求时下载，未授权写入时仅可读，绝不启动下载中的程序。SAF provider 创建文件可能自动重命名、无原子 rename；不得覆盖现有文件，不保证无原子能力 provider 的自动补齐成功。先对缓存核验版/hash，写入安全临时文档，再用安全且不覆盖的发布方式；无法保证时明确提示手工保存/复制，清理本次临时文档并保留原件。目录绑定和当前 manifest 在最后发布前重新核验。
6. 旧 Windows/Android 的 manifest 是已有 kind=material、body=【拾忆资料文件 v1】；旧版看到普通资料记录不会因新 kind 破坏同步（不新增不可解析类型）。旧客户端仍可同步 manifest，不能显示本机绑定或假称已读完整文件。
7. 测试：真实 desktop 已验证，Android JVM fixture 验证逻辑及 MCP schema，真机 Android document provider 验收需电脑/ADB或用户设备可用；不要以模拟代替。提交独立功能分支，保留最新两项竞态回归。待关联候选完成再合并四个重叠文件，避免重复修改模板。



## Android 候选结果

- 新增本机系统目录授权和任务专用应用目录。加密绑定文件与任务库分开，禁止系统目录 URI 进入同步、备份、界面响应或 MCP。保守支持系统外部存储文档提供程序的专用目录，拒绝其他提供程序和根目录。
- 查询、读取和恢复沿用当前任务 stamp 与条目 updated_at。两次检查之间变更权限、目录绑定代次或任务状态会拒绝返回。MCP 读文件期间释放连接锁，停止服务能够让仍在处理的调用失去授权。
- 应用目录用不覆盖的原子发布操作。系统目录走下载校验和用户主动分享缓存副本，保留已有文件。只读授权可读取，系统授予的写权限即使持久保存，也不会用于自动写入系统目录。
- 未加入 PDF parser。已登记 PDF 仍可按链接恢复。DOCX 仅解析 word/document.xml，拒绝外部 XML 声明及超限内容。
- 可复跑：python tools/check_android_task_folders.py --android-jar <API35 android.jar> --zxing <zxing.jar> --json-jar <JVM org.json.jar> --http-deps <缓存目录>；可加 --ecj <ecj.jar>。无 Android 设备时这只验证编译、合成存储和真实 127.0.0.1 MCP；还需真机验证 Android 文件选择器、持久授权重启、系统文件提供程序和 DSH Go。
