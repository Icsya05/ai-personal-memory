# 任务与普通记忆关联候选验收

基线为 recovered-task-memory-links（e8752a8），兼容对照为 recovered-preview10（f7c5d90）。仅合成数据，代码未发布或部署。

## 数据和升级边界

* 原任务密文仍只允许任务头和旧类型条目。任务收件箱使用同一套严格检查。旧端的本地关联编辑不会跨端传播。未发布实验版如果已向自己的测试库写过含 L 行的任务快照，新代码会拒绝该异常快照。本次没有对这类库做在线迁移。
* 关联使用独立的 /associations-v1 加密域、修订号和 CAS。仅传关联代际 ID、任务 ID、记忆 ID、类型和时间，墓碑仅含代际 ID 与删除标记。未见对象保持待到达，已确认删除淘汰代际。两个设备独立添加同一对时保留编号字典序较小的一代。墓碑长期保留，密文上限 2 MiB，压缩前 3 MiB。达到容量时停止关联写入，保留本机内容。
* 桌面 SQLite 在同一事务中检查库变更和关联版本。桌面加密备份有待到达关联或解除记录时用格式 7，旧备份可继续读取。Android 沿用原子任务文件，独立保存关联版本、待到达和墓碑，写入时同时检查普通库与任务库的状态。手机恢复为新任务，绝不把原关系转给副本。
* 私人 Site 新增只读 shiyi_task_associations。target 为 T 开头的任务编号或 32 位普通记忆编号，query 可选，offset 从 0 开始，limit 上限 6。仅使用同一账号、连接和授权下当前普通 V2 投影与任务 v1 投影的交集。选定范围在客户端和 SQL 两次检查，查询还复核当前普通上传批次、三域版本、能力令牌有效期和记录有效期。只返回授权端点，绝不返回关联代际编号。普通投影没有跨设备统一的单条版本号，返回真实 vault_revision、revision 和 association_revision。翻页应核对三个值。
* 关系投影只存服务端密封的编号对，实时联查已有的普通 V2 和任务投影。此处沿用服务端可解密的已授权投影模式，原生加密密钥不交给 Site。未实现远程写关系。启用任务授权的界面已提示授权交集包含关联。

## 迁移前提

supabase/associations-v1-candidate.sql 是待独立审查的一次性增量候选。需已有普通 V2、任务 v1、原生账号校验、投影密钥及 shared-storage-budget-v2，之后才能配合新版 Worker 和客户端。两张新表均启用 RLS，应用角色没有直接表权限，使用受限函数。两个专用触发器与原域共用同一预算行，正常安装不重算原账本。不得在其后用旧版预算初始化脚本重算账本，旧脚本不含新增域。无生产操作。旧服务器缺 RPC 时，任务同步仍走 v1，关联显示待同步。

## 复核方法和结果

云端 Linux，Node、PGlite 0.6.4 和 pgcrypto、Python SQLite、Java 21、ECJ。SHIYI_PGLITE_FIXTURE_DIR 指向安装 PGlite 的隔离目录，NODE_PATH 指向其 node_modules。SHIYI_LEGACY_CLOUD 使用 f7c5d90 独立检出的 personal_memory/web/cloud.js 绝对路径。SHIYI_ANDROID_CP 包含测试用编译输出及 org.json。所用命令如下。

    node tests/association_sidecar.mjs
    node tests/association_native.mjs
    python -m unittest discover -s tests -p test_task_cloud.py
    node tests/task_cloud.cjs
    node tests/account_wide_task_sql.mjs
    node tests/account_wide_task_pending.cjs
    node tests/account_wide_site_worker.mjs
    node tests/private_site_worker_bounds.mjs
    node tests/account_wide_projection.mjs
    node tests/account_wide_connector.mjs
    node tests/reference_cloud.cjs

以上均通过。第一套用真实旧版 JS 读写任务、旧 Python 解析、加密关联 CAS 和 Worker /mcp 与隔离 SQL 联查，包含同编号双账号、两域单独撤回、上传批次更换、三域陈旧、已过期记忆、选定范围、跨实例、OAuth 与匿名拒绝、容量超限回滚。过期通过改变合成投影的有效日期构造。第二套用真实桌面 SQLite 和 Android SyncProbe，传输层为隔离内存 RPC，关联先到后重启，再送任务和记忆，手机解除后桌面反查，验证备份副本不自动继承和过时状态拒绝。Python 任务测试 12 项通过，含加密备份恢复到空库。另通过普通便携备份用例。

Android 全部 Java 源使用现有 Android API 35 类库中的 Android 相关类和 JDK 标准类编译通过。未构建 APK，未在真机或 Windows 安装包运行。未使用生产凭证、真实记忆、线上数据库或实际 ChatGPT 手机端。平台身份头由合成 Worker 请求提供，无法证明生产网关身份。未重复全套。test_account_boundary.py 在 Linux 跳过。test_reference_backup.py 通过 2 项，test_legacy_overlay_does_not_replace_canonical_remote_edit 在本分支和原 f7c5d90 都因非 Windows 不允许非空库恢复而受阻，待 Windows 复验。
