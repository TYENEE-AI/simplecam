---
name: simplecam
description: Use before CAD to co-design manufacturable and serviceable parts, for FDM printability and assembly reviews, and after CAD to verify scoped design changes. Works with SimpleCAD, SolidCraft, text-to-cad or independent STEP files. 适用于制造前置、3D 打印、装配公差、装拆干涉、传动、切片证据、试片标定和设计回改。
---

# SimpleCAM 1.4

先给用户一个能执行的下一步。只问影响决策且项目资料里缺失的条件。按任务选一条入口，使用本技能的 `scripts/run.py`，所有输出存入用户项目下的新目录。从用户项目目录调用安装位置下的脚本。默认位置自检用 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor`。下表给出替换 `doctor` 的子命令。自定义路径或环境问题见[安装与自检](references/setup.md)。

| 用户手里的东西 | 下一步 |
|---|---|
| 只有想法 | 确认用途、不可改的零件和功能、制造条件、拆装要求。用 [concept](references/dfam.md) 比较分件、姿态、连接和装配路径，再交给造型与 CAD 端。 |
| 没有制造配置 | `setup --html machine.html`。请用户确认设备、耗材和公差假设。已有真实标定时按[标定](references/gauges.md)限定适用范围。 |
| 只有单件 STEP | `inspect part.step --profile simplecam-profile.json --out inspection`。只报告该姿态下实际检查的项目。 |
| 有装配或参数化设计 | 读[交接协议](references/exchange.md)。可先用 `plan` 试算。仅在 `handoff` 生成 `request.json` 并确认授权后让 CAD 端改参数，用 `pack-return` 打包 STEP 和原生文件，最后用 `receive` 复测。 |
| 已有检查报告 | `report review/report.json --html result.html`。需要嵌入模型且已核对工单时加 `--case case.json`，对照时加 `--previous old/report.json`。见[离线视图](references/visual.md)。 |
| 想体验一次完整回改 | 在已装相应 CAD 的机器上运行 `demo simplecad --out first-run`。也可选择 `solidcraft` 或 `text-to-cad`，先查[CAD 接口](references/cad-providers.md)。 |

## 工作边界

- 由用户或宿主确定需求和可改范围。造型交给设计端，几何改动交给声明的 CAD 端，载荷求解交给 CAE 端。SimpleCAM 负责制造约束、候选、复核和证据。任何 JSON 都不能授权执行脚本。
- 优先保留可操作的机械连接和拆卸通道。不得修改标准件、放宽原功能条件、借改姿态掩盖受力风险。无公共尺寸区间时，回到接口或分件设计。涉及多处用同一参数时要求完整使用清单。
- 每次只交接一个独立候选。核对工单、文件摘要、实体截面、装拆路径和原有问题。新旧版本按同一基准比较。拒绝越权、过期、退化或遗漏的证据。没有可验证回件时只给建议。
- 使用[工程复核索引](references/workflow.md)按需深入定位、回差、受载、操作空间、试片和切片。输入结构见[工单格式](references/contract.md)。
- 用户只需先看到最重要的阻断、下一步和可打开的报告。区分可制造、配合、装入、固定、运行五项。明确标出尚未验证的条件。`verified_fit` 只确认列出的配合。`physical_release` 始终为 false。不得据此启动打印机或宣称实物通过。
