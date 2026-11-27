# MySQL＋Redis 本地服务

2026-11-16：项目自己的MySQL与Redis容器已实际运行并通过连接检查。正式Live后端已经使用MySQL＋Redis；旧SQLite仅保留作实验历史。完整说明见[动态后端实现与运行](../项目工程文档/14-动态后端实现与运行.md)。

从项目根目录依次执行：

```powershell
python deploy\prepare_local_env.py
docker compose --env-file deploy/.env -f deploy/compose.yaml config --quiet
docker compose --env-file deploy/.env -f deploy/compose.yaml up -d --wait
.\.venv-contract\Scripts\python.exe api-contract\init_database.py
.\.venv-contract\Scripts\python.exe api-contract\check_services.py
```

MySQL仅绑定127.0.0.1:3307，Redis仅绑定127.0.0.1:16380。随机凭据首次生成到忽略提交的deploy/.env，已有文件不覆盖；不需要写进Python源码。

初始SQL来自dynamic_backend/schema.py，共16张表，没有商品或URL种子。Docker仅在新数据卷首次初始化时执行初始SQL；后续通过init_database.py检查和补充兼容结构，不手工重复执行建库SQL。发现不兼容旧字段时会停止，不删库；原v2开发检查点的时间字段可通过migrate_datetime_precision.py作无损精度扩展。

VS Code选择“启动后端（API＋Worker）”同时启动接口和取数后台。此Compose只负责数据库和缓存。停止容器可用compose stop，数据卷保留；不要为排错随意删除数据卷。

服务测试前运行api-contract/prepare_test_database.py，创建隔离库digital_selection_test；测试只清理该测试库及各自Redis命名空间，不清空正式库。

nginx/app.conf.example仍为后续单机部署的可选样例，当前未安装或运行Nginx。Android本地USB调试不依赖它。样例没有HTTPS证书，当前游客作用域也不是公网认证。

2026-11-18商品关联升级已追加product_profile、source_association、discovery_attempt三张表；旧记录保留。使用init_database.py追加兼容表，API与Worker同时重启，避免旧进程消费新任务。
