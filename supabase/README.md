# 拾忆双向同步预览

项目管理员在专用 Supabase 项目的 SQL Editor 里执行 setup.sql。可单独执行 check.sql 以临时身份验证权限和并发更新，测试数据会回滚。使用邮箱密码登录，保留邮箱确认。默认邮件服务只给组织成员发送验证邮件，对外开放需另配 SMTP。

### preview.10 候选服务端升级（管理员）

已运行 16 MiB 普通记忆及 V2 私人连接的项目，先核对真实迁移记录与权限。不要重复执行旧 `setup.sql`、`tasks.sql`、V2 或覆盖旧 feature flag。新版须依次审查并应用 [参考资料独立快照](references.sql)、[长任务远程接口](../integrations/chatgpt-private/sql-candidate/structured_task_v1.sql)、[参考资料远程接口](../integrations/chatgpt-private/sql-candidate/structured_reference_v1.sql)、[三域一次授权](../integrations/chatgpt-private/sql-candidate/whole_library_pairing_v1.sql)、[共享容量 v2](shared-storage-budget-v2-candidate.sql)。每一步确认事务成功、权限隔离，保持现有容量配置；全部完成后部署匹配的私人 Site Worker 和签名客户端。仅在隔离账号测试，不应使用真实用户资料作为迁移测试。若后续发布失败，暂停新功能入口，不删除数据库中的用户数据。

新服务中普通记忆为 16 MiB、长任务和参考资料各 4 MiB 密文上限；参考资料同步需设备启用。跨账户免费项目采用 300 MiB 默认逻辑密文预算（保留已有配置），不是数据库磁盘配额；容量不足时拒绝增加、允许减量，不自动丢弃用户内容。旧设备不会写参考资料表。预览文件尚不等于实际生产部署，具体状态查看发布说明。

### 可选的长任务同步

使用 0.7.0 预览版 4 时，在同一项目另执行 [tasks.sql](tasks.sql)。它使用独立的加密快照和按账号隔离的权限。旧版普通记忆客户端不会写入这张表。用户须在每台设备上单独选择「同步长任务」。普通库和任务库各有 4 MiB 密文限制。项目管理员无需接触用户的同步口令。详见[长任务说明](../docs/long-tasks.md)。

### 邮箱验证后的跳转

在专用项目的 Authentication → URL Configuration 中，把 Site URL 设为你控制的 HTTPS 验证页完整地址，保存后用新邮件验证。默认的 localhost:3000 在手机或没有运行开发服务器的电脑上打不开。保留默认注册邮件中的 `{{ .ConfirmationURL }}`，邮件要先交给 Supabase 验证。不要把按钮直接指向静态页面。

[默认静态页面](verification/index.html)只回执注册，加载时清除地址参数。页面显示不等于已登录，实际认证仍由客户端完成。如需同时启用密码找回，使用下方生成的同一入口替代默认页。已有其他登录流程的项目不要直接覆盖 Site URL。

### 找回登录密码

1. 管理员在仓库根目录运行 `python tools/build_verification.py ../shiyi-auth-page "<项目ID>:<sb_publishable_开头的公开密钥>"`，用实际值替换占位符和尖括号。输出目录必须尚不存在。每个项目独立生成，只使用和应用相同的公开连接码。生成器限定可请求的项目并更新脚本 CSP 哈希。不要填管理密钥或个人会话。
2. 在自己控制的专用 HTTPS 源发布输出的 index.html。使用最终完整路径作为 Auth 的 Site URL，避免重定向和通配。建议响应头添加 `Cache-Control: no-store` 和 `Content-Security-Policy: frame-ancestors 'none'`。不接入分析、第三方脚本、日志采集或邮件链接跟踪。保留注册和 Reset Password 模板中的 `{{ .ConfirmationURL }}`。对外发信需要已验证的 SMTP 或发信钩子，默认服务只给团队成员投递。
3. 用专用测试邮箱确认注册、邮件回跳、找回及新密码登录。客户端按 [Supabase 邮箱密码流程](https://supabase.com/docs/guides/auth/passwords)发送邮箱，不传自定义回跳。此页只支持 [隐式回调](https://supabase.com/docs/guides/auth/sessions/implicit-flow)，不处理 PKCE、OAuth 或需要额外身份验证的变更。未配置重置页的旧站点收到邮件也无法完成改密。
4. 使用最新邮件，仅在本人申请后操作。回调加载时清除网址参数，忽略刷新令牌。重置会话仅在本页内存保留，最长十分钟，刷新、离开或一次有效提交后需重新申请。提交时先用 Auth 核实邮箱再更新密码，更新后尝试注销本次恢复会话。页面不保存会话，不保证已签发的访问令牌立即失效。链接有效性仍由 Auth 控制。网络断开无法确认结果时，请先尝试新密码登录。原独立同步口令不能通过邮件找回。

本地验证用 Node、Playwright、Edge 和 Python 运行 `node tests/password_reset.cjs`，可用 PYTHON 指定解释器。测试拦截所有页面请求，仅使用合成项目和账号。另可运行 `python tools/check_verification.py` 检查默认注册回执。传入页面网址时只使用无参数的回调页地址，不要传真实邮件链接。

### 客户端设置

通用客户端首次连接需要项目 ID、英文冒号和 Publishable key 拼成的连接码。请勿使用服务端密钥。私人构建可在构建副本中填写 cloud.js 的 defaultProject，勿提交私人配置。电脑点「账号与同步」，安卓点「连接 → 账号与同步」。注册验证后在两端使用相同邮箱、登录密码和独立同步口令。首次成功登录绑定本机库。退出会保留本机副本和绑定。请把同步口令另存到安全位置，丢失后不能用邮箱重置它。

拾忆打开时自动同步，关闭后下次打开补同步。只同步本人条目和历史，未同步 Notion 原文、其他主体、授权及设备设置。删除优先，离线改动冲突时当前云端版本生效，另一份转入历史。同步不能替代独立备份。

每个账号一个加密快照，上限 4 MiB 密文。有改动时交换整份快照，空闲只核对版本。客户端按项目和用户 ID 派生密钥，使用 PBKDF2-SHA256 600000 次及 AES-GCM，版本绑定在附加认证数据中。会话存储使用 Windows DPAPI 或 Android Keystore。账号邮箱、大小、访问时间和版本号对服务提供商可见，本机业务数据库沿用原来的保护方式。

在仓库根目录运行 node tests/cloud.cjs 进行独立测试，需要 Node 22 和 @electric-sql/pglite。

### 私有构建预填项目

构建时可把 `SHIYI_DEFAULT_PROJECT_FILE` 指向工作树外的一行公开连接码文件，格式为 `项目ID:sb_publishable_…`。Windows 在打 ZIP 时注入，Android 在正式 APK 构建时注入。默认值只用于预填。用户仍需主动登录或注册，已有项目绑定优先，未绑定时可在「高级项目设置」里更换。未设置该选项时维持手动连接；合成 APK 不读取此选项。发布前检查项目、发信、HTTPS 回跳和跨账号隔离。
