# MySQL＋Redis 本地服务

## 区域赛候选 1.0.0-rc.2：本机单机演示，不是公网部署

### 从同一冻结提交生成、复核候选包

先在已授权的项目 Git 检出中核对完整提交、工作区清洁、子模块锁定；源码 ZIP 供审读，不是一份带 Git 历史或模型权重的检出。新机器需先从获准仓库取得对应提交（README 留作占位，具体仓库地址由队伍提供），并执行 `git submodule update --init --recursive`。原生依赖严格按提交指针获取，不打包其大体积 GGUF/词汇数据、私有配置和本机运行数据。依照仓库已有 Python 依赖锁与 Android Gradle/SDK 配置准备环境，不用新版本替换锁定依赖。先生成/核验契约，再提交冻结源码；之后不再修改跟踪文件。

Windows 中文路径时，`--android-alias` 指向同一个 Android 根目录的已有 ASCII 路径或目录联接（不是第二份代码）。以下变量分别设置为已安装的 SDK、已验证 JDK 和真实 ASCII 路径，输出路径每次新建：

    .venv-contract\Scripts\python.exe deploy/build_frozen_android.py --role arm64 --out output/新的冻结目录/build-arm64 --sdk "$SDK" --jdk "$JDK" --android-alias "$ANDROID_ALIAS"
    .venv-contract\Scripts\python.exe deploy/build_frozen_android.py --role qa-x86_64 --out output/新的冻结目录/build-qa --sdk "$SDK" --jdk "$JDK" --android-alias "$ANDROID_ALIAS"

必须串行构建。脚本核对实际 Git SHA/原生依赖与干净工作树后传入 Gradle，候选 APK 的程序清单内记录完整 SHA 和构建角色；真实执行 JVM 套件，校验 APK 签名 v2、包名、版本、ABI、内嵌提交及原时间戳，保留原始 Gradle/JUnit/包 SHA。未指定冻结提交的普通开发包标为 development-unbound，不可用于正式候选归档。ARM64 调试 APK 是正常手机安装候选；x86_64 及两个 androidTest 包均是隔离测试产物，不能冒充同一 ARM64 实机安装包。

整体验收人员另保留同一完整 SHA 的后端 JUnit、运行时探测、报价证据对照、实际模拟器最终仪器测试日志，以及 integration-receipt.json。后者明确 source_commit、backend_junit_sha256、runtime_report_sha256、quote_ablation_sha256，并在 instrumentation 内登记 app_sha256、test_apk_sha256、log_sha256、tests、failures、emulator=true、physical_device=false。分开的实际仪器测试日志可合并原始成功输出；失败尝试单独保留，不用旧版回执。组装与只读验证：

    .venv-contract\Scripts\python.exe deploy/build_frozen_candidate.py --out output/新的冻结目录/distribution --arm-build output/新的冻结目录/build-arm64 --qa-build output/新的冻结目录/build-qa --backend-junit <本提交完整后端XML> --runtime-report <本提交运行探测JSON> --quote-ablation <本提交报价对照JSON> --instrumentation-log <本提交仪器日志> --integration-receipt <本提交回执JSON> --sdk "$SDK" --jdk "$JDK"
    .venv-contract\Scripts\python.exe deploy/verify_frozen_candidate.py output/新的冻结目录/distribution --expected-commit <完整冻结SHA> --sdk "$SDK" --jdk "$JDK" --repo .

独立复核器实际重新验 ZIP 条目/源码 blob、APK manifest/签名/ABI、JUnit、回执和所有文件摘要；缺失、多余、伪造版本或不匹配 SHA 都不通过。提供获准的本地检出时，额外对照该真实 Git 树。清单保留原始日志哈希，导出的日志去除本机用户路径等非必要信息，原件仅在本机。自签 debug 证书不是公开发布证书，清单哈希也不等于第三方签发的安全证明。

仅在用户授权的 ARM64（Android 8/API26 或以上）目标设备上，确认实际 APK 摘要/签名、设备序列号及现有安装兼容性后，由用户或测试人员执行：

    adb -s <已获授权的设备序列号> install -r <DigitalSelection-1.0.0-rc.2-arm64-debug.apk>
    adb -s <已获授权的设备序列号> reverse tcp:8765 tcp:8765

签名冲突停下，不卸载、不清数据；逐项完成同包真机清单之前不宣称正式1.0.0或公开发布。模拟器仪器证据不替代物理ARM64手机和真实购物账单。

所有服务绑定回环。已准备并配置本机 MySQL/Redis 后，在同一检出目录启动 API、分析 Worker、选购 Agent Worker；本地 Qwen 可用于有界场景理解，不可用则显式降级。可直接使用已有 VS Code 配置「启动后端（API＋Worker＋Agent＋本地模型）」，或在独立终端从 api-contract 目录运行：

    ..\.venv-contract\Scripts\python.exe -m uvicorn live_server:app --host 127.0.0.1 --port 8765
    ..\.venv-contract\Scripts\python.exe -m dynamic_backend.worker
    ..\.venv-contract\Scripts\python.exe -m dynamic_backend.agent_worker
    ..\.venv-contract\Scripts\python.exe local_model_server.py

从根目录执行 `.venv-contract\Scripts\python.exe deploy/probe_regional_runtime.py output/新的验收目录` 可检查实际服务/架构就绪并另行跑 Mock HTTP 回放，不读个人记录、不创建正式商品任务、不改配置。此探测在临时回环端口自启自停，不代表常驻部署。新环境另需项目的依赖和原生子模块；不应把旧机器配置和模型文件写进源码包。Web 反代样例默认也只监听回环，不含公网认证、证书或正式账号。见[48 号交接](../项目工程文档/48-区域赛候选交付与冻结门槛.md)。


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
