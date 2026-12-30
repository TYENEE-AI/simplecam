# 工程复核索引


**先核对定位，再复验变更。** 用[定位与自由度](locating13.md)声明要保留的运动、导向、双侧限位和终点避让。auto-plan 仅在授权范围内求解局部退让，原几何端重建。检查[同条件证据](evidence13.md)，同一任务须有工作位置与进退的正向见证，历史告警消失不得当作通过。

**设计入口**　先定义功能和验收目标，以[共同尺寸与受载可行域](domain12.md)联合筛选构型、驱动参数及载荷路径。按[规则与工艺条件](process12.md)核对打印方向、支撑去除、夹持和工具。不能确定时保留具体补证任务。

**改版与验证**　用[统一入口](routing12.md)预检并分派可执行修复。由几何端执行，按[功能面和装拆状态](states12.md)复核工作与维修。比较 paired 中的数值、证据覆盖和遗留问题。测量后按[双扁实测与独立盘次](drive_trials12.md)回写，严格区分计算和实物证据。

**有传动、滑动导向或实测反馈时**，在首次建模前按[功能公差与回改](transmissions11.md)声明目标和可改范围。导出后分别核对[工作段和回差](drive_section11.md)、[局部受载间隙](loaded11.md)和[同批测量](learning11.md)。旧档用 study 只读复核。adapt 生成独立改版请求，宿主用 adapt.run 执行一次重建和复查。目标未定、数据失配或复测未完成，保留待核。

**协同设计从[接口到复测](loop10.md)开始。** 在候选中计算[双端尺寸及作业](synthesis10.md)，在工程阶段用 dfma 和 [补证任务](obligations10.md) 追踪载荷与工具。已有驱动特征调用 bind-features、auto-plan，宿主授权的改动通过 loop.run 独立重建。按[局部和逐层检查](regions10.md)复核，case-index 只作同条件参考。

**从零设计先做 [DfAM 构型比较](dfam.md)**。读用户需求与标准件接口，写功能区、允许分界、相对运动、受力与维修保留区。先运行 concept，保存第一次候选与拒绝理由。将候选空间给造型端，按可改范围与安装约束选择。decide 绑定功能到产品实例，把 decide.json 作为 case.dfam，采用 handoff.json 的 brief、装入动作、坐标与方法。plan 与 intent.build 走[同一前置检查](preflight.md)。缺证允许有记录的探索，硬冲突不进入正式导出。无可用尺寸时调用 rethink 带着原报告切换分支，原设计工具负责重建。实际工况变更交给工程端重算。未做 concept 的旧件只能称为复核。


新建或修改 CAD 时先读取[设计工单与导出回执](intent.md)。在设计端声明源参数与可改范围、功能面、配合上下限、不可改件、运动相位、拆装路径和载荷。用 intent.build 在生成前保存工单，在同一版次发布原生记录和 STEP。任何改版均核对回执并重新检查相关的尺寸、路径、受载和切片。旧件补录标明来源，缺证维持待核。

在选外形之前先确认用途、不可修改的库存件和功能、制造设备、操作人和可用工具。将未知写入任务，保留可逆选项。面向拼装产品，优先考虑一体成形、可拆卡接或紧固。胶接需要显式说明理由和作用面。

## 制造与装配规则

1. 立项时读[规则选择与复核](rules.md)，运行 rules 与 hardware 查本机目录。以设备、批次、工艺、特征和工况筛选。把不可变接口、功能上下限、允许修改的尺寸和必测位置写进工单。原位打印间隙与分件配合分开处理。
2. 按[连接选型与规格](joining.md)逐处比较一体、卡扣、旋转卡口、连接件、螺纹与必要胶接。在 joining.json 中区分资料齐备、附条件建议和缺另一端。解释选型依据、排除理由、装入与维修方式。禁止为了降低零件数合并活动件或标准件。
3. 已有生产盘时核对[实际路径与几何](deposition.md)。关注支撑接触、桥接方向、局部截面、功能孔和退出空间。按 [专项标定](process_tests.md) 补本机能力。已有孔销数据仅用于其已证范围。
4. 改版必须用 --previous 和原判据复查。保留旧的阻断，直到有对应的正向证据。仅在明确要求维护规则时执行 rule-change，历史投影和审批记录单独保存，生产任务不得自行批准新规则。

## 使用方法

以下命令采用默认安装路径。在项目目录执行，输出保留在项目中。建议使用 Python 3.11。执行前读 [输入与调用](contract.md)。只需查机型时直接运行 catalog。路径相对于案例 JSON。

```text
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rules
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" hardware
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" catalog
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" catalog P2S
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" plan case.json --out jobs/concept
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" verify-intent jobs/revision/case.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" codesign "$HOME/.agents/skills/simplecam/assets/slider.case.json" --out jobs/slider
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" codesign case.json --out jobs/review
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" check case.json --run shell --out jobs/R1
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" check changed.json --run shell --previous jobs/R1/report.json --out jobs/R2
```

1. **构型**。读取设备能力，生成至少一种可行分件、摆放、支撑拆除和装配构想。把可用包络、工具通道和保留的视觉特征交给 Genovate。首轮 plan 不调用切片或 CAD 求解。按选择的方案分别存档，改壳后不要混用其他分支的盘和动作。
2. **尺寸**。由标准件和约束确定参数范围。先用 plan 求配合区间，再让原 CAD 工具创建实体、接口和装配关系。使用 SolidCraft MCP 时复用原文档和可编辑参数，保持库存件几何与功能。不要从三角面片猜测花键、实际供货或止退。
3. **复核**。读取 [装配契约](assembly.md)，检查每个连接的装入动作、工具、保持方式和工作行程。逐件给出定向 STEP 与工艺。只对新增或失效的定制件运行 --run，可重复指定。已核的外部记录经绑定后复用。标定、载荷或切片缺失时给出下一项具体操作。
4. **闭环**。先读 report.json 的 questions、feedback 和 changes.history。只采用 edits.json 中仍满足输入哈希和原始值的白名单参数赋值。其他情况把问题部位、允许改动与关联件交给原 CAD 工具。变更后重新导出、重新绑定并复查受影响件。性能或材料方向改变时把实际工况交给 SimpleCAE。修改无进展、没有可行区间或关键数据缺失时，返回冲突和可选路径，禁止通过扩大允许误差、删去失败件或改变用途来消除问题。
5. **试制**。试制候选按材料汇总。核对机器、板材、耗材、方向、禁区和首层，用 print3d 按现有预设切片。实测同向试片，回填首件，再按动作试装。模型包、切片、打印及实装分别记录。不得依据本技能的输出直接下发打印任务。

## 可动装配

为运动机构优先用 `codesign`。查看 `codesign.json` 与四份独立记录，再对照原装配及整机五问。四项能力共用实例、单位、工艺和版本。随包滑块只测试输入与算法，没有实物、切片或强度证据。

1. [规划](planner.md) 从基准、装配组、方向与先后约束生成候选。复查错误顺序，中段障碍和工具可达性。分开统计新生成动作、预装与沿用的证据。
2. [运动副](kinematics.md) 绑定库存接口，区分壳体和输出轴，核实驱动、从动、铰点、运动关系和区间。候选关节有歧义时回到设计端。
3. [制造与受载](coupling.md) 核算质量、重心和驱动需求。缺少有效数据时列出复算请求，先审查支承、载荷和网格，再独立启动 SimpleCAE。工艺改变需重验。
4. [全行程](travel.md) 将尺寸、偏心、回差和变形回填。对待核区间启用 `refine_levels`，保留反例。改动后再次运行 `codesign --previous`。禁止将情景试算、过盈配合或已知接触统一放行。

## 制造与装配闭环

新任务在 case 增加 [closure 配置与回改授权](closure.md)。plan 可先估连接尺寸和卡扣变形。codesign 按配置加入制造、装配和验证证据。查 closure.json 的 scope、未请求的检查、风险变化和 requests。未请求、缺证及已通过要分开。

- 造型确定前列出外观面、受力方向和支撑拆除入口。在 CAD 实体上比较[打印姿态](orientation.md)，做[薄壁、起印与可达性抽查](localcheck.md)。
- 用[功能面与三维定位](contacts.md)区分导向、接触与碰撞。检查紧固件有效长度、卡接回弹、退出和工具通道。先尝试重排，末态相交则回 CAD。候选须重复测量。
- 按[盘与切片回读](slicing.md)验证源模型和真实切片。用同设备同批次的独立试片回写预算。原 CAD、CAE 工况与既有交付物均保留，工程合并由各自的工具负责。

## 对用户的结论

实体阶段，关键孔轴与止口可设置 `probe_fits: true`，用总装坐标写出局部核验点。相同定义的多个实例需逐一检查安装位置。对封框、套轴等后续难以触及的零件，增加先封闭再装件的错误顺序对照，确认检查能捕捉中段干涉。回改后同样复查相邻件、导向与传动。按 trial.json 的系统状态和步骤提示决定是否只能预演，即使 hold 为空也需看系统阻断和缺失证据。

分别回答能否制造、尺寸是否合适、能否装入、能否固定、装后能否工作。先说最早需要修改的设计决定，注明具体对象、证据和覆盖范围。pass 只覆盖该项已检查的数字条件。区分警告、未核与硬冲突，尤其禁止把压入轨迹当作保持力证明。当前仅支持 FDM 预检与装配，CNC 任务交由 Text-to-CAD 的独立工艺检查，保留刀具与装夹条件。

## 装配公差标定

用户希望打印量规、测孔轴、试配、回传设备能力或按实测复算时，先读[装配试片与能力库](gauges.md)。用 gauge-kit 从已确认的布局和打印方案生成测量工单，使用 gauge-form 导出本地引导。用 calibrate 将完成记录追加到独立库，gauge-library 核对设备和批次。依据经授权的 metrology.targets 在 CAD 前与复核时使用同范围数据。严禁将不同批次、支撑、轴向或截面的数据覆盖原设计公差。模拟数据不入实测库。
