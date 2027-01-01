# 长任务集合与记忆有效性：集成候选

- 普通记忆保存正文；任务关联记忆 ID，允许一条记忆属于多个任务。阶段和小阶段独立规划，完成须有证据。
- 默认长期保留；明确选择仅任务期间有效后，所有关联任务均完成时退出当前检索，原文留作历史。暂停不等于完成，重开任务或由本人重新关联可恢复。
- 新入口创建普通记忆并关联。旧尝试与进度记录仍可查看，不自动删除或猜测合并。桌面创建为原子事务；Android 新建后关联失败时保留记忆并明确提示手动关联，避免重复创建。
- 保留策略包含独立 change_id，以版本化加密侧路同步；冲突停止，不按设备时钟覆盖。备份保留策略，旧备份仍可恢复。
- 云端候选门禁需核对真实数据库函数、表及间接调用。启用后旧普通同步接口拒绝访问；旧 V1 Site 授权存在时拒绝启用，不擅自撤权。V2 授权保留，含失效 ID 的旧上传不可读，客户端可原授权重新发布过滤后的投影。服务端不能从密文推导失效 ID，依赖已升级可信客户端。
- 离线测试覆盖 Python/SQLite、加密 JS、Android JVM、PGlite SQL、私人 Site 投影及浏览器宽度。PGlite 单进程不能替代 PostgreSQL 多连接并发验证；Android JVM 不代表真机 Keystore、WebView 或安装升级。

## 发布前
1. 核对生产 SQL 的真实函数签名、权限、调用链、预算触发器与 v2 上传/发布结构；在隔离环境验证并发、授权保留和回滚。
2. 用原签名及可信更新清单构建 Windows/Android，验证旧版覆盖升级、原数据保留、账号同步及实际后台/真机流程。
3. 确认所有设备与 Site 协议可升级后，协调迁移、客户端和私人 Site 更新；检查失效记录不再对外提供。旧设备已有本地副本无法由服务器撤回。
4. 发布前不要对真实数据启用候选迁移或门禁。不要将模拟测试写成生产验收。

## 测试入口
- `python -m unittest discover -s tests -p test_retention_exchange.py`
- `node tests/retention-merge.cjs`、`node tests/retention-sync.cjs`
- `node tests/retention-client-gate.mjs`（需要 PGlite 0.6.4）
- `node tests/association_native.mjs`（需要 SHIYI_ANDROID_CP 指向编译好的 SyncProbe 和 org.json）
- `python tools/check_collection_browser.py <chromium>`（需要 Playwright）
- `android/MemoryRetentionCheck.java` 为隔离 JVM 验收。
