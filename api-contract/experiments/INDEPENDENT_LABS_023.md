# 0.23.0 独立测评：怎么复核

这里验证的是指定设备能否从发布者原文取得有条件的实测数值，不是用一小批型号估算全站覆盖率。原站可能会更新页面。**来源文件的哈希证明版本一致，不证明发布者的实验结果一定正确。**

- [验收索引](independent_lab_acceptance_023.json) 仅保存本次采样的公开原页 URL、采集时间、完整 SHA-256、型号和数值计数；不进入产品运行时。网站全文只在本地原始快照目录，不随代码发布。
- **提供原文：** 两批合计 10 篇，9 篇取得有适用范围的数值，共 16 条。Sony WH-1000XM6 原文虽可读，没有取得本适配器可绑定 ANC 状态的续航数值，因此没有填入。
- **只输入型号，从公开目录冷启动：** Sony A6700、A7 IV、MacBook Air 13/15 M4、iPad Pro 13 M4、iPad Air 13 M2，在 2026-12-31 的一次联网采样中合计 13 个独立目录/原文响应，取得 10 条；离线逐字节校验后重放，6 个阳性与 1 个阴性的结果均一致。这里的十条与直链组重叠，不能相加。
- **Watch Series 10 的区别：** ChargerLAB 的中国版 42 mm A2998 原文分别记录充电至 50%/80%/100% 的 38/62/96 分钟（原装线、Apple 20 W、25 °C，起始电量未披露）；不代表其他地区或尺寸。其公开分类本页未列该表、未提供静态下一页；Notebookcheck 的公开系列目录列出 Series 9 和 11，未见 Series 10。当前不可据名称冷启动取得该篇测评，给出原文可核实。Series 11 的 S10 芯片不是 Series 10 的同机身试验。
- **不要交叉比：** 亮度未披露、固定 150 cd/m² 和各样机自身最高亮度是不同续航工况。Sony A6700 的 4K25p/4K120p 与 A7 IV 的 4K 全画幅读出不能跨模式排序，后者的对应段落没有给出帧率。厂商标称也不属于这里的实测数值。

## 复跑（仓库根目录）

```powershell
# 用项目的 Python 环境。--out 必须是空的新目录，不覆盖历史快照。
.\.venv-contract\Scripts\python.exe api-contract/experiments/verify_lab_cold_start.py --out output/lab-live-new --model "Sony a6700" --model "iPad Pro 13 英寸 M4" --model "Apple Watch Series 10"
.\.venv-contract\Scripts\python.exe api-contract/experiments/verify_lab_cold_start.py --replay output/lab-live-new

# 若保留本地首批原始页，可离线复验显式链接输入，不需数据库或网络。
.\.venv-contract\Scripts\python.exe api-contract/experiments/replay_independent_labs.py output/roadmap-023-resume/lab-public/manifest.json output/roadmap-023-resume/lab-public/replay.json

.\.venv-contract\Scripts\python.exe -m pytest api-contract/tests/test_independent_labs.py api-contract/tests/test_independent_lab_discovery.py api-contract/tests/test_price_media.py api-contract/tests/test_dynamic_sources.py -q -p no:cacheprovider
```

验收时四个定向测试文件合计 89 项通过（另有 1 条库弃用告警）。实际文章重放、模拟结构回归、HTTP/API/安卓端到端是三个不同层次；这里不把前两项当作客户端验收。若原站要求验证、没有唯一机型、没有原文数据，保留未知，不尝试绕过。
