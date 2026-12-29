# DigitalSelection Android

## 当前版本

`0.22.0-refactor`（versionCode 48）保留原页面入口和操作。Android 主页面由导航、候选、对比、导入、测评及工作台组件组成。报价时效与后端按同一组样例核对。构建与未验收项见[43 号记录](../项目工程文档/43-工程重构与回归.md)。

`0.21.0-agent`（versionCode 47）增加「对比 → 总览 → 按需求选购」。选取商品后可直接点场景预设，也可以写明预算、容量和使用偏好。展开商品查看每个数值的依据，点「单项对比」可单独查看原有指标。自然语言补查需要后端与 Agent 执行器，本机京东读数不上传给选购 Agent。见[42 号开发记录](../项目工程文档/42-自然语言选购与主动补查.md)。本版单元测试未执行，需在 Android Studio 运行，真机未验证。

## 历史检查点

`0.20.0-regional`（versionCode 46）将京东页面价与已选配置核对，增加「对比 → 总览 → 下单前核查」。调试包可在「工作台 → 打开离线档案 → 同题评测」对照规则和手机模型，逐题导出 JSON。题库、计分和复验步骤见[区域赛记录](../项目工程文档/41-区域赛配置核价与同题核查.md)。本版尚未真机验收。

`0.19.6`（versionCode 45）在红米 K70 验收过清空对比和返回货架。见[38 号记录](../项目工程文档/38-当前版本进度与真机验收.md)。

2026-11-23：Android0.8.0-evidence-audit/versionCode12新增“指标→核对与缺口”，读取结果版本固定的核对快照，提供证据与补充资料入口。56项本地测试、APK构建通过；本轮未安装/真机。对应后端0.9.0及完整记录：E:\软件创新大赛\项目工程文档\22-多源证据对齐与核对模块.md。


2026-11-19：Android0.7.0-screenshot-ocr（versionCode11）新增用户选择截图、核对表单、文字框回看、价格类型/商品关联与纠错。54项本地测试与两条受控图片真机流程通过，最终安装包已留在红米K70，临时测试包移除。OCR在本机后端CPU执行，未直接在手机运行；系统图库返回由测试替代，未读取个人图库。后端0.8.1准备方式和全部边界：E:\软件创新大赛\项目工程文档\21-截图OCR证据提取与核对实现.md。


2026-11-18：Android0.6.0-chinese-media（versionCode10）已加入极客湾整机测试、充电时长/曲线、B站视频资料子栏目及作者/分P信息。后端0.7.1的充电横轴已经过秒到分钟校准；43项本地测试通过。极客湾与影视飓风来源边界、实际HTTP及最终真机状态见 E:\软件创新大赛\项目工程文档\20-国内实测与B站视频数据接入.md。完整视频ASR/OCR、全网搜索及京东个性化到手价尚未实现。


2026-11-18：Android 0.5.0-price-media（versionCode 9）已在红米K70安装并接入后端0.6.0的prices/reviews。新增价格/测评分栏、报价条件/时效、实测时长图、ANC/商品筛选和证据入口。37项本地测试与2条真实后端真机旅程通过；本轮实际取得2条USD网页标价和3条媒体实测。App没有预置验收商品链接，京东个性化到手价及B站视频仍未接入。详细记录：E:\软件创新大赛\项目工程文档\19-价格与媒体测评移动端接入.md。


当前为Kotlin＋Jetpack Compose手机端联调版（0.1.0-mock）。商品、报价和测评均来自本机FastAPI Mock，不是实时购物检索或模型推理结果。工程名不等于正式参赛作品名称。

## 已接通的流程

- 输入任务文字并选择固定模拟场景，创建任务、轮询进展、读取结构化结果。
- 单品、同类、跨类、待确认、部分来源失败等场景。
- 预算修改通过PATCH更新输入版本，再读取新执行结果；图表使用已返回版本的预算。
- 成本/重量条形对照；可筛选、可点选采样值的曲线；缺失点保留断点。
- 点击指标查看历史版本证据、测试条件、资料类型与来源。
- 连接错误、超时、停止等待、继续查看、版本冲突与格式异常处理。

输入文字会提交给后端，但当前返回资料由Mock场景决定，不代表已实现真实商品检索。停止等待只停止客户端轮询，不声称取消服务端任务。

## 代码入口

- [MainActivity](app/src/main/java/com/example/digitalselection/MainActivity.kt)：页面入口、会话与连接配置。
- [AnalysisScreen](app/src/main/java/com/example/digitalselection/ui/AnalysisScreen.kt)：表单、状态、结果块、图表和证据对话框。
- [AnalysisCoordinator](app/src/main/java/com/example/digitalselection/ui/AnalysisCoordinator.kt)：任务流程、取消、版本一致性和错误处理。
- [HttpShoppingApi](app/src/main/java/com/example/digitalselection/data/ShoppingApi.kt)：HTTP调用、幂等键、版本头及有限重试。
- [ContractJson](app/src/main/java/com/example/digitalselection/data/ContractJson.kt)：接口解析、金额/单位/引用检查和未知结果块兼容。
- [模型](app/src/main/java/com/example/digitalselection/model/AnalysisModels.kt)：类型化数值、证据、曲线、任务与结果。

数据流：用户操作→Coordinator→HTTP接口→任务/执行/结果→StateFlow→Compose图块。Android任务协调器是确定性客户端流程，不是已实现的AI Agent。

## 本机运行

Python后端工作区：E:\软件创新大赛。先在VS Code用“启动 Mock 后端（8765）”F5运行。

连接安卓手机并开启USB调试与USB安装，执行：

```powershell
& 'E:\Android\Sdk\platform-tools\adb.exe' reverse tcp:8765 tcp:8765
```

Android Studio打开本工程，选择app与手机并Run。默认接口地址http://127.0.0.1:8765，可在App“连接设置”修改。断开USB、重启ADB后可能需要重新建立映射。

本地HTTP仅由debug网络配置放行127.0.0.1、localhost、10.0.2.2，正式构建未配置API地址。Manifest只有正常网络权限，没有读取相册、定位等权限。

## 构建与验证

本机使用Android Studio自带JBR25，满足工程的Gradle daemon条件：

```powershell
$env:JAVA_HOME = 'E:\Android\AndroidStudio\jbr'
.\gradlew.bat :app:assembleDebug :app:testDebugUnitTest --max-workers=2
.\gradlew.bat :app:assembleDebugAndroidTest --max-workers=2
```

现有17项本地测试覆盖接口快照、金额与缺失值、单位校验、重试幂等键、PATCH版本、历史证据与旧请求不覆盖新任务。

真实设备流程位于[MobileBackendJourneyTest](app/src/androidTest/java/com/example/digitalselection/MobileBackendJourneyTest.kt)，依赖运行中的本机Mock和USB端口映射，未注入假API。两项旅程检查分析→预算重算→证据→曲线缺失点，以及待确认→来源失败。

后端工作区中api-contract/check_android_fixtures.py可只读检查Android测试资源仍与后端导出示例一致；tmp/run_mobile_backend_journeys.py负责安装/运行当前项目的设备测试并保留App数据。

MainActivity的mock_scenario与auto_analyze Intent参数只在DEBUG生效，用于固定场景设备检查；正常启动不自动分析。测试窗口临时保持亮屏，未改系统锁屏设置。

## 下一阶段

接入真实商品与测评来源，补充截图/链接输入与持久化任务，再用审核样例实现并评估领域抽取、可比性及Agent工具流程。当前不能把Mock数字或联调通过当成真实模型效果。
