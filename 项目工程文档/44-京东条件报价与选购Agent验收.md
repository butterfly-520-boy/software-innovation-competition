# 0.23.0：条件报价、选购 Agent 与接口契约验收

2026-12-31。基于本地 `codex/regional-refactor-022` 工作树中的 `0.23.0-evidence`（versionCode 49），未覆盖其他未提交的区域赛改动。本轮不增加商品来源，只验证“用户确认的京东页面读数能否正确进入选购决策”。

## 使用者会看到什么

以 2,000 元预算为例：测试商品公开标价 2,399 元。如果用户本次勾选的京东页面标价为 1,999 元，Agent 可以据它核对预算，但不把它写成整个平台的公开价格。如果 1,999 元是会员价，结果必须停在“先核对优惠资格与应付金额”，不能宣布商品符合预算，也不应指示刷新公开价来判断会员资格。券后价、新人价、到手价、补贴后价遵循同一规则。此处全部金额都是受控测试样例，不是实时价格。

- 行为：保留原有条件价的“待核实”判断；纠正返回给客户端的下一步动作（`price` 改为 `ask`）及首条摘要。服务端没有替用户确认优惠资格。
- 契约：通过 `api-contract/export_contract.py` 导出，得到 55 个路径、77 个 HTTP 样例、3 份独立 Schema。与原工作树相较，生成文件中只有 `openapi.json`、`openapi.yaml` 有内容差异；没有手改生成文件。
- 新增 16 项测试：[14 项决策边界](../api-contract/tests/test_jd_quote_decision.py)涵盖五类优惠、精确到分的预算、5 分钟有效期及未来时间、跨配置/重绑、显式同意与重复提交条目；[2 项队列集成](../api-contract/tests/test_jd_quote_service.py)走真实 FastAPI 路由、MySQL/Redis 与 Worker，检验请求幂等、公开报价不被设备读数覆盖、普通价完成和会员价待核对。上游页面受控，未调用真实大模型。

## 本轮实测

1. 修复前：契约漂移定向检查与两组既有测试合计 **59 通过、1 失败**（运行时 OpenAPI 与磁盘版本不符）。新决策测试首次运行 **9 通过、5 失败**，五类个人条件价返回的缺项动作均是 `price` 而不是 `ask`。两项失败记录均来自本轮终端输出；未将旧记录改写为通过。
2. 首轮[默认后端回归](../output/coverage-023/regression-7fba4dedd03947f3a6e44cb4ce26d1b1/pytest.log) **360 通过、83 跳过**。另有 [17 次本机 Mock HTTP 请求](../output/coverage-023/regression-7fba4dedd03947f3a6e44cb4ce26d1b1/mock-http-summary.json) 通过。此轮早于新增的两项服务集成测试及最终提示调整。
3. 真实服务已启用后的[定向回归](../output/coverage-023/regression-7fba4dedd03947f3a6e44cb4ce26d1b1/journey-01.log) **44 通过**。包含上述 16 项、动态契约漂移检查及专业指标套件，不能与下项叠加统计。
4. 当前工作树的[最终后端全量回归](../output/coverage-023/regression-7fba4dedd03947f3a6e44cb4ce26d1b1/services-01.log)为 **445 通过，0 失败，0 跳过**，101.33 秒，1 条既有 Starlette TestClient 弃用提示。[JUnit 明细](../output/coverage-023/regression-7fba4dedd03947f3a6e44cb4ce26d1b1/services-01.xml)。真实服务测试仅用 `digital_selection_test` 和测试 Redis 命名空间。测试后已确认本轮启动的 MySQL、Redis 均已停止，保留数据卷。

## 复验与参赛表述边界

先按照项目 AGENTS.md 准备项目专用 MySQL/Redis 和隔离测试库；避免与其他使用同一测试库的套件并行。以下从项目根目录运行，测试临时目录每次新建，不覆盖以前的记录。

```powershell
$env:PYTHONUTF8='1'
$env:RUN_SERVICE_TESTS='1'
Push-Location api-contract
$tmp = "../tmp/coverage-023-" + [guid]::NewGuid().ToString('N')
..\.venv-contract\Scripts\python.exe -B -m pytest tests -q -p no:cacheprovider "--basetemp=$tmp"
Pop-Location
```

本轮未改 Android 源码，未执行 Android 单元、重打包或操作红米 K70，未做真实账号核价。不能把这次后端通过写成真机验收或实时购物验证。另核对了 12 月 29 日留存的[公开货架样本](../output/coverage-023/catalog-join.json)：50 个商品中有 10 款手机；该快照里 2 款识别出单一型号、5 款未解析、3 款有歧义；两款进入 SOCPK 检索的型号均无对应实测记录。因此不能把“页面匹配 10 款”写成“能展示 10 款实测”。下一轮优先对这 10 条做离线重放：核清版本明确的条目，保留多型号歧义，再在真机验证有证据和无证据两种展示。