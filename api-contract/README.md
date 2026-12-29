# 数码选购App接口契约与本机模拟服务

## 当前接口及验收

0.22.0 仍可用 `server:app` 联调真实与演示流程。只需要真实接口时可从本目录用 `uvicorn live_server:app --host 127.0.0.1 --port 8765` 启动，另启取数和 Agent 执行器。该入口不会加载演示目录。各模块职责和验收结果见[43 号记录](../项目工程文档/43-工程重构与回归.md)。

选购模式复用 `POST /v1/live/tasks/{task_id}/agents`，提交 `mode="purchase"`、当前 `result_id` 与 `goal`。任务结果的 `shopping` 字段含已解析条件、各候选、引用和待补项。省略模式时仍使用通用补查。默认回归 284 项通过、83 项跳过。包含额外本机模型实验的完整回归 368 项通过、0 跳过，使用受控网页输入。详见[42 号记录](../项目工程文档/42-自然语言选购与主动补查.md)。

正式服务使用 `server:app` 的 `/v1/live` 接口。当前 OpenAPI 共 55 条路径、59 项操作。商品与资料移除入口为 `POST /v1/live/tasks/{task_id}/comparison/remove`。能力接口保留 `inputs_per_task=20`，对比商品上限为 6 件。独立 Mock 服务及导出示例可用于复现旧场景。

区域赛开发版按商品与配置校验报价，按实测条件拆分记录。默认回归 194 项通过、69 项跳过，使用隔离 MySQL 和 Redis 的全量回归 263 项通过、0 跳过。两次使用同一套测试，数量不能相加。参见[41 号记录](../项目工程文档/41-区域赛配置核价与同题核查.md)。[38 号记录](../项目工程文档/38-当前版本进度与真机验收.md)保留校赛版本的真机和回归数据。

## 历史检查点

2026-11-25实际探索性训练：后端0.13.0、47路径51操作，205项测试通过。用户授权的AI来源复核分支已用40对真实来源记录训练轻量分类JSON模型，并注册只读研究对照接口；人工数据默认隔离、无独立测试或生产购物判断接入。修复具体来源范围被覆盖的问题，复核页区分人工/AI标签与训练重叠。见[28号文档](../项目工程文档/28-AI来源复核与真实样本探索性训练.md)及output/domain-learning-stage3/checkpoint.json。

2026-11-25辅助复核与训练管线：后端0.12.0、46路径50操作，198项后端测试通过。新增本机复核页（8787）、Qwen辅助草稿接口、learning_experiment.py训练/预测工具与JSON分类权重。真实候选8对、人工标签0条，真实训练仍被就绪检查阻止；受控夹具训练不代表真实效果。复核页启动和数据边界见[27号文档](../项目工程文档/27-辅助复核工作台与训练对照管线.md)。训练可选依赖位于requirements-learning.txt；现有手机端不变。

2026-11-24数据与评估第一阶段：后端0.11.0，21表、45路径49操作；新增候选采集、版本化标注、冻结导出及无泄漏划分，learning_cli.py支持标注/导出/规则基线/预测评估。最终189项测试通过，实际生成6对未标注候选，未训练模型或生成真实质量分数；Android未改。按用户额度约束保存到独立检查点，详见[26号文档](../项目工程文档/26-垂直模型数据与评估第一阶段.md)及output/domain-learning/checkpoint.json。

2026-11-24新增客户端手机本机离线AI：Android0.10.0-phone-offline/versionCode14使用JNI/llama.cpp在K70直接运行Qwen3 1.7B，对已保存证据进行核查并生成待补材料计划。69项Android本地测试、后端停止时的真实手机旅程通过，最终三步17.446秒；电脑4B服务继续保留，后端及OpenAPI未变。详见[25号文档](../项目工程文档/25-手机端离线证据助手实现与验证.md)。这不表示离线获得新购物或测评数据。

2026-11-24真机更新：证据核对＋Agent已在红米K70通过完整真实模型旅程，包括结果自动更新、记录恢复及模型调用开始后的停止，临时测试包已移除。详见[24号验收](../项目工程文档/24-证据核对与Agent真机验收.md)。模型仍在电脑本地；本段覆盖以下“未安装/真机”的旧状态。

2026-11-23本地Agent：后端0.10.0，新增真实本地模型动作规划、7个受限工具、独立Agent Worker、调用/时间额度、停止、版本隔离与持久日志；19表、40路径/44操作。免费Qwen3 4B Q4_K_M及Ollama已装在本项目E盘目录，模型推理在电脑本地，不是Android直接推理。Android0.9.0-local-agent/versionCode13已加入智能补查界面并完成62项本地测试和构建；本轮未安装/真机。真实模型已完成媒体查询、分析刷新和历史记录保留验证，最终后端测试及证据见output/agent-module/checkpoint.json。VS Code使用“启动后端（API＋Worker＋Agent＋本地模型）”。详见[23号记录](../项目工程文档/23-本地模型Agent模块实现与验证.md)。本段覆盖下文旧的“Agent未实现”状态。

2026-11-23证据核对：后端0.9.0，18表、35路径/39操作；新增按result_id读取的audit接口与不可变核对快照，按协议/系统/版本/价格类型分组，支持确定单位换算、冲突溯源及资料缺口清单。155项后端、56项Android本地测试和实际HTTP联调通过。Android0.8.0安装包已构建，本轮未安装/真机。规则补查建议不等于自主Agent。详见[22号记录](../项目工程文档/22-多源证据对齐与核对模块.md)。新部署/升级需运行init_database.py增量创建核对表。

2026-11-19截图OCR：后端0.8.1新增私有截图识别/核对版本、预览与确认接口；17表、34路径/38操作。使用RapidOCR3.10.0＋ONNX Runtime1.32.0本地CPU预训练模型，首次显式准备权重，识别请求不使用外部OCR云。确认后生成用户截图报价与图片框选证据，纠错保留历史；截图时间未核实，不称实时到手价。149项后端、54项Android本地测试及2条受控图片真机旅程通过。完整准备命令、来源与测试边界见[21号记录](../项目工程文档/21-截图OCR证据提取与核对实现.md)。旧截图输入未明确引用核对版本时不会自动沿用旧确认。

2026-11-18最终真机补验：单位校准后的两条红米K70实际后端UI旅程通过；极客湾续航/充电图/录像、影视飓风作者与原链接均核验。临时测试包已移除、App数据保留。最终记录在output/chinese-media/device-final-confirmed；此前安装取消不再是当前阻碍，旧单位图仍标无效。详见[20号记录](../项目工程文档/20-国内实测与B站视频数据接入.md)。

2026-11-18国内来源：后端0.7.1，31路径/34操作、16张表。新增SOCPK整机续航/充电曲线、B站公开元数据和任务videos接口；从动态商品型号匹配测试记录并自动关联录像，影视飓风视频支持用户补充与账号/型号核对。141项后端测试、43项Android测试通过，实际京东与影视飓风链接已完成独立HTTP验证。充电横轴按发布者原始秒数据转为分钟，并交叉核对充满时长；以live-phones-final为准。完整说明与真机状态见[20号记录](../项目工程文档/20-国内实测与B站视频数据接入.md)。未取得京东个性化到手价、未完成全文视频解析或训练模型。

2026-11-18移动端补验：Android0.5.0已接入prices/reviews，新增独立价格与测评栏目。37项Android本地测试、2条红米K70实际后端UI旅程通过，取到2条标价、3条媒体实测，验证筛选、证据与刷新版本；保留App数据并移除临时测试包。详见[19号验收记录](../项目工程文档/19-价格与媒体测评移动端接入.md)。下文18号文档的“未接手机”仅描述其当时的后端开发阶段。

2026-11-18价格与媒体接入：后端0.6.0，30路径/33操作、16张表。新增任务prices/reviews接口，公开报价保留SKU、市场、有效期与新鲜度；首个媒体适配为SoundGuys实测续航，由公开目录动态发现并核对型号。真实只输入2条商城链接，自动取得2条美元标价和3条媒体实测；121项后端测试及两次完整HTTP验证通过。本轮未接手机，未实现京东到手价、B站视频、全网媒体搜索、训练模型或Agent。后端测试及实际输出见[18号实施说明](../项目工程文档/18-价格与媒体测评数据接入.md)。下文“价格/媒体仍缺失”是此前检查点，不能推断所有平台现在都可取数。

2026-11-18真机补验：后端0.5.1加入容量/地区/购买范围展示标签，修复同型号不同容量难区分的问题。红米K70上的真实API UI验收2项通过，107项后端回归通过；原文URI与浏览器小窗正文另核对。详见[验收记录](../项目工程文档/17-两商品对比真机验收.md)。

2026-11-18商品关联更新：后端版本0.5.0，增加规范身份/配置、官方目录发现及任务内证据关联。28路径/31操作，16张表。新增associations/discovery接口，返回配置差异矩阵和有证据的官网参考图数据。官方目录支持范围在capabilities.official_discovery_families中明示，未启用全网媒体搜索。详见[实现记录](../项目工程文档/16-商品身份关联与对比实现.md)。API和Worker需一起重启。

2026-11-18补充：已支持京东3.cn短链接和通用页误识别检测，来源接口增加title供手机展示；本机Redis使用16380。红米K70真实复制导入已展示标题/SKU，但暂无价格/测评数据。接口/取数进程当前由本轮后台验证脚本运行。详见[真机验收](../项目工程文档/15-红米K70购物入口真机验收.md)。

最新正式路径（2026-11-16）：server:app的/v1/live已接入动态输入＋MySQL/Redis＋独立Worker，26路径/29操作，不导入固定七型号目录；旧SQLite试验仅通过pilot_server:app显式复现。MySQL/Redis已实际联通。VS Code选择“启动后端（API＋Worker）”，完整运行与能力边界见[实施说明](../项目工程文档/14-动态后端实现与运行.md)。旧Mock保留，其77组样例仍只覆盖13个演示操作。下文较早尚未迁移/全部模拟的描述属于旧检查点。

最新检查点（2026-11-11）：新增`/v1/live`真实来源实验，现有`/v1`Mock不变。56项后端测试通过、真实HTTP18次通过；SQLite保存实验数据，仍有固定七型号目录。用户已明确要求正式流程改成动态分享/查询输入＋MySQL/Redis，详见[架构修订](../项目工程文档/13-动态输入与存储架构修订.md)。不能把该试验称作通用商品接入或已迁移MySQL。20个路径、22个操作已导出OpenAPI，77条固定HTTP样例仍仅覆盖旧Mock的13个操作；真实来源HTTP证据在`output/real-source-integration/real-http-report.json`。下文较早“无真实接入/全部内存”的表述仅描述旧Mock。

更新：2026-11-10。用户已确认 **Python后端＋Kotlin Android端**。本目录完成接口契约、类型约束和联调Mock；不是购物产品的业务后端成品，没有接通购物网站、测评媒体、OCR、Agent或训练模型。

后续状态（2026-11-11）：E:\AndroidProjects\DigitalSelection已从默认工程更新为手机端联调版，真实连接本Mock；17项本地测试、2项红米K70真实UI旅程通过，另验证跨类方案。详见[首轮联调记录](../项目工程文档/10-移动端与后端首轮联调.md)。下文原有“尚未创建Android工程”属于较早检查点，以本段及当前选题状态为准。手机仍只使用虚构数据，不能据此宣称真实取数或模型已完成。

## 交付文件

- [openapi.yaml](./openapi.yaml)：OpenAPI 3.1.1，可导入支持3.1的接口工具。
- [openapi.json](./openapi.json)：同一规范的JSON版本，包含请求与响应示例。
- [固定模拟交互](./examples/http-exchanges.json)：77组HTTP交互，覆盖13个接口操作。
- [分析结果Schema](./schemas/result.schema.json)、[创建任务Schema](./schemas/task-create.schema.json)、[证据Schema](./schemas/evidence.schema.json)：可独立用JSON Schema Draft 2020-12校验。
- [models.py](./models.py)：字段、互斥类型和语义校验。
- [mock_api.py](./mock_api.py)：可运行的FastAPI内存模拟服务。
- [验证脚本](./verify_contract.py)、[契约测试](./tests/test_contract.py)：规范、样例、版本/重试/异常及真实HTTP验证。

契约源为models.py、路由声明和export_contract.py；JSON/YAML/独立Schema/样例由脚本生成，勿单独改某份导出文件。运行服务的/openapi.json来自相同模型和路由；离线导出额外附带固定示例及说明。

## 本地运行（PowerShell）

以下从项目根目录执行，Python环境已在本次工作中创建。其他电脑首次使用需先安装Python并创建环境；本次验证环境为Windows、Python 3.13。

```powershell
Set-Location -LiteralPath 'E:\软件创新大赛'
python -m venv .venv-contract
.\.venv-contract\Scripts\python.exe -m pip install -r api-contract\requirements-lock.txt
.\.venv-contract\Scripts\python.exe -m uvicorn mock_api:app --app-dir api-contract --host 127.0.0.1 --port 8765
```

服务运行后访问http://127.0.0.1:8765/docs，或读取http://127.0.0.1:8765/openapi.json。所有JSON响应有meta.data_mode="mock"，响应头也有X-Data-Mode: mock。Ctrl+C停止，内存任务会清空。默认只监听本机。

用另一终端创建一个跨类模拟任务：

```powershell
$headers = @{'Idempotency-Key'='demo-create-001'; 'X-Mock-Scenario'='cross_category'}
$body = '{"inputs":[{"kind":"query","entry":"search","payload":{"text":"demo comparison"}}]}'
$created = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/v1/tasks' -Headers $headers -ContentType 'application/json' -Body $body
$taskId = $created.data.task_id
$runId = $created.data.active_run.run_id
Invoke-RestMethod -Uri "http://127.0.0.1:8765/v1/runs/$runId"
```

正常模拟任务约0.3秒转入成功，仅用于展示状态流转，不代表模型或采集性能。查询任务可得到latest_result_id，再GET /v1/tasks/{task_id}/results/{result_id}取结果。queued/running时按poll_after_ms轮询；needs_confirmation时显示确认项，failed时显示issues。

## 可选模拟场景

创建任务时用X-Mock-Scenario选择，生产输入中不保留此控制项：

| 值 | 演示内容 |
|---|---|
| single_product | 单品解读、成本/重量、模拟曲线和证据 |
| same_category | 两台虚构手机对照 |
| cross_category | 虚构手机与含示例镜头的相机方案 |
| needs_confirmation | 模糊产品/配置，PATCH明确候选后继续 |
| partial_source_failure | 一个模拟来源失败，保留已有结果并显示缺失 |
| stale_result | 第一批执行延迟，条件更新后的执行先完成 |
| failed_run | 执行失败，不返回购买建议 |

模拟目录有六品类、七个虚构产品；每类只有明确列出的模拟指标，不代表已支持真实全品类分析。输入任意真实链接不会抓取链接，只按固定场景返回虚构结果；图片只做文件头和大小检查并暂存内存，不运行OCR。不得把这些样例作为真实效果证据。

## 与接口草案v0.1.0相比的具体化

1. 成功响应统一为data与meta，错误统一为error与meta，便于区分模拟/真实数据与定位请求。
2. 任务写入使用Task-Revision / If-Task-Revision应用层版本头，替代旧稿ETag / If-Match。任务响应包含变化中的执行状态，用输入revision冒充整份响应的强ETag会混淆HTTP语义。请求重放先检查Idempotency-Key，再检查当前输入版本。
3. Input.kind有五种互斥类型；图块type有summary、metric_comparison、series_chart、capability_matrix、evidence_issues五种。Kotlin应据kind/type映射明确的数据类型。
4. 数值区分number（value/unit）、money（amount/currency）、boolean、text与missing；证据额外支持series原始序列。金额amount为十进制字符串，不传浮点金额。曲线y=null表示缺失点，前端显示断点，不补0。
5. 证据引用包含evidence_id与version；证据详情支持?version=1回查历史版本。用户纠正形成新版本，旧证据和旧结果不覆写。
6. PATCH出现的constraints/alternatives整体替换，省略则保留，不接收显式null；constraints={}恢复默认约束，alternatives=[]清空候选并进入待确认。
7. 首轮图片PNG/JPEG/WebP，最多10MiB；每次输入1—20条、任务累计最多100条、方案最多6个；搜索limit为1—50；幂等键1—128字符、按同Mock分区/方法/路径保留24小时。这些是首轮工程参数，可经测试修订。

If-Task-Revision缺失返回428，版本落后返回412；同一幂等键携带不同请求返回409。重放会返回原写操作的快照，后续当前状态通过GET重新获取。错误格式和状态码均列在规范中。

X-Mock-Session仅分隔本机演示任务，默认local-demo，不是可信身份认证。生产匿名会话/认证和部署仍需单独实现。同屏授权在Android侧完成；上传screen图片不表示Mock已取得任何手机权限。

## Kotlin端可以开始对接什么

- 搜索、分享和截图上传转成统一Input；截图先POST /v1/assets，再用asset_ref创建/补充任务。
- 按Task/Run展示进展、确认与失败；数据放在响应data下。
- 按结果块渲染文字、指标、曲线、能力矩阵与证据问题；ID按字符串，金额按字符串，revision按整数，曲线纵坐标允许空值。
- 修改条件携带当前Task-Revision，使用新的幂等键；网络重试复用同键。
- 只把同时匹配当前task_revision与active_run.run_id的结果当作当前结果，历史结果另行查看。

真机通过USB联调时，可使用adb reverse tcp:8765 tcp:8765访问本机服务；Android调试配置还需允许相应本地HTTP连接。这里尚未创建Android工程或验证真机。

## 生成与验证

```powershell
.\.venv-contract\Scripts\python.exe api-contract\export_contract.py
.\.venv-contract\Scripts\python.exe api-contract\verify_contract.py
```

验证包含：OpenAPI结构；YAML/JSON一致；全部示例请求/响应；独立Schema；错误输入；多品类Mock结果；异步状态；幂等重试；旧版本拒绝；旧执行晚返回；证据纠正与历史快照；图片和分页；真实本机HTTP请求。报告输出到verification目录。模拟服务只在HTTP验证期间短暂启动，验证后自动停止。

Schema检查结构、类型、必填、枚举、互斥、精度和部分条件关系。跨字段单位一致、引用是否存在、时间序列排序等还由Python语义校验和服务逻辑检查；不能声称OpenAPI能证明真实数据正确或模型结论可靠。

## 已完成范围与后续

本轮交付可用于Kotlin页面联调和Python接口实现。真实来源、OCR/模型、持久化任务执行、生产访问控制、Android界面与真机测试尚未完成。界面原型和每类具体指标/测试条件仍需继续细化；扩展契约需同步导出文件、样例与测试。

一手规范依据：[OpenAPI 3.1.1](https://spec.openapis.org/oas/v3.1.1.html)、[JSON Schema 2020-12](https://json-schema.org/draft/2020-12/json-schema-validation)、[FastAPI测试](https://fastapi.tiangolo.com/tutorial/testing/)、[OpenAPI校验器](https://openapi-spec-validator.readthedocs.io/en/latest/)。
