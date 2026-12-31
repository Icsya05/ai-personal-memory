# 关联与资料目录整合候选
基于 preview10 的独立候选，不是已发布版本。合并 association-sidecar、桌面目录和 Android SAF，补齐 Engine 与 MainActivity 的冲突分支，另合入里程碑日期口径修复。
实际通过：8 项本机资料、19 项项目、12 项任务云端 Python 测试；task_cloud.cjs、association_sidecar.mjs、association_native.mjs；Android 官方 API 35 编译、TaskMaterialFolderCheck、MaterialFileCheck、TaskHandoffCheck。原生 JVM 测试使用本次整合源码重新编译。
仍需：Windows 安装包与原生目录、Android 真机 SAF 与后台、真实跨设备升级；生产 SQL 迁移需按部署流程审核，站点发布与签名未执行。无真实账号数据用于测试。
