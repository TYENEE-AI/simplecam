# 作业与接口

首次使用先读 [CAD 交接与回改](exchange.md) 与 [安装](setup.md)。下列工程输入沿用稳定的 simplecam.case/1。

使用 [concept、decide、rethink 与 patterns](dfam.md) 和 [建模前检查](preflight.md)。接口可选，旧案沿用原证据等级。

新增可选的 [rulebook 与 manufacturing](rules.md)、[joining](joining.md)、[deposition](deposition.md) 和 [process_tests](process_tests.md)。plan 与 codesign 共用筛选和选型。report.manufacturing 给出本次独立文件及 SHA-256，report.rules 为绑定的规则结果。原始证据和标定工单独立保管。

设计端通过 [design 与 intent](intent.md) 在生成前提交可追溯的约束。旧的 simplecam.case/1 仍可读取。可通过 [制造闭环](closure.md) 添加工艺、装配和切片检查。

用文件与 CLI 调用，同一项目每个修订使用独立输出目录。标准输出为 JSON 摘要。退出 0 表示写出报告，退出 2 表示输入或命令错误。使用前检查输出与案例版本相符，不能依赖上次的同名文件。

## 协同复查

`python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" codesign "$HOME/.agents/skills/simplecam/assets/slider.case.json" --out jobs/demo`。此命令执行 check 的检查并启用四个服务，支持相同的 --previous 和 --run。使用 check 时仅启用输入 codesign 中的服务，其中 coupling 与 travel 自动引入 kinematics。plan 仍用于概念期。将样例目录和结果分开，按版本保留。旧案需要显式指定机构输入，缺失字段产生待核项。

| case.codesign 子对象 | 输出 | 使用说明 |
|---|---|---|
| planning | planning.json | [候选路径、预算与阻挡](planner.md) |
| kinematics | kinematics.json | [接口、关节、采样位姿、运动上界](kinematics.md) |
| coupling | coupling.json 和 cae/*.request.json | [质量、驱动、证据与复算](coupling.md) |
| travel | travel.json | [逐对预算、区间细分、风险见证](travel.md) |

codesign.json 与 report.codesign 汇总四项。artifacts 中 sha256 校验原文件。每个文件内的 result_sha256 校验移除其自身字段后的规范 JSON，stages 中的 result_sha256 用于比较服务原始结果。读取当前引用清单，不从旧目录自动收集请求。报告的 case_sha256、report_sha256 绑定输入与结论。脚本采用 UTF-8、键排序、紧凑 JSON，禁用非有限数。摘要用于一致性检查，来源可信性需另行确认。

测试解释器 Python 3.11+，运动与间隙模块使用 numpy 2.4.4、manifold3d 3.5.2，真实几何用 build123d 0.10.0 和 OCP 7.8.1.1.post1。求解环境与 Text-to-CAD 单独配置。缺少依赖时检查对应 findings，进程正常退出也可能有未核项。

## 最小输入

```json
{
  "schema":"simplecam.case/1","project":"bench","revision":"v1",
  "intent":"定位销保持原规格，导向套可以拆出",
  "machine":{"model":"P2S","nozzle_mm":0.4,"layer_mm":0.2,
    "tolerances":{"printed":0.10,"stock":0.05,"offset":0.05,"face":0.10}},
  "parts":[
    {"id":"shaft","stock":true,"sku":"S-5"},
    {"id":"shell","stock":false,"material":"PETG","bounds_mm":[12,12,8],
     "rotation":[[1,0,0],[0,1,0],[0,0,1]]}
  ],
  "fits":[{"id":"pilot","kind":"locate","model":"pair","parts":["shell","shaft"],
    "values_mm":[4.8,5.0],"min_mm":0.05,"max_mm":0.60,
    "parameter":{"part":"shell","name":"bore","index":0,"limits_mm":[4.6,5.6]}}]
}
```

这些数字是示范假设。未提供的容差保持未知。输入标识符需独立且稳定。相同几何的多个实例仍需独立实例 ID。使用 UTF-8 JSON，长度 mm，矩阵为行主序，避免非有限数字。路径均可为绝对路径或相对案例文件的路径。仅加载可信的本地工程。

## 三类输入

- 机器。model 使用 catalog 中的精确键名。自定义设备显式给出 build_mm、nozzle_mm、layer_mm。机型默认喷嘴需核实，mode 使用 build_modes_mm 的键，多头交集选 dual_intersection。inset_mm 为平面各边预留值。工艺仅 fdm。可用 machine.preset_sha256 和 machine.plate 标识实际预设和打印板。材料表是已摘录子集。目录无法证明特定设备的尺寸精度。壁厚与底厚按两道线、两层进行预筛。未知和丝印、切片禁区等须另核。
- 实体。parts[].stock 为布尔值。外购件保留 sku，原装和预装状态分开。check 使用 file、sha256、matrix_mm（4×4 装配变换）。定制件还需 material、rotation（文件坐标到打印坐标的 3×3 右手旋转），可选 lot、plate、step、display_only、bounds_mm（打印方向三边长）、wall_mm、floor_mm、temp_c、support_removable。aabb_mm 是装配坐标的两角。仅几何为实心长方体时填 geometry 为 box。
- 装配。见 [动作与连接](assembly.md)。外部工况记 motion_hash，更新后会要求复查。issues 列表可追加真实阻断或未核项，字段与 findings 相同。artifacts 列表使用 kind、file、sha256 绑定试制包或指南。不得直接复用来源不明的外部 verdict。

## 尺寸预算

fits 列表每项提供 id、parts、kind、model。values_mm 依次为容纳尺寸与被容纳尺寸，min_mm / max_mm 是允许的差值。pair 用两个总尺寸偏差的和，并在紧侧扣去两倍偏心。chain 的 terms 为顺次相加的 printed、stock 或 face。pitch 用两个同尺寸打印配合的 uses 编号、pitch_mm 和双方 features[].center 检查孔距，按四项打印误差预算紧侧。manual 保留待核。hold 指向实际需更改或核实的零件。几何重测后写入 source_hashes 和 geometry_evidence 并留存原始测量。未绑定的预算仅供设计试算。

可选 parameter 仅用于允许修改的首个定制尺寸。只有上下限充分、相同参数的所有区间有交集且当前值越界，才生成区间中点建议。没有 limits_mm 时保留配合试算并请 CAD 端补边界，无交集时阻断。mode 为 proposal 时没有源几何，只供构思。cad_request 由 CAD 端校对 case_sha256、source_sha256、旧值、单位与参数归属后重建。拆分、合并用 lineage 映射被移除的旧 ID 至新 ID 数组。运动与标准件更改独立复核。

花键、齿形啮合、螺纹啮合和键槽的局部尺寸差不足以确认实际轮廓，分别用 spline、gear_mesh、thread_engagement、keyway。其它有轮廓要求的接口设置 requires_profile 为 true。外形尺寸预筛后仍须专项验证，不自动赋值。

## 几何与工艺证据

- plan 使用标准库，支持尺寸、声明包络、预定路径和装配关系。check 的原生 STEP 轨迹使用当前 Python 已安装的 build123d 和 OCP。没有精确几何环境时保留未核。
- --run ID 调用 Text-to-CAD 的 cad.build123d.dfm。优先使用环境变量 SIMPLECAM_CAD_PYTHON 指向的解释器，再查当前 Python 和本机 CAD 缓存。开发验证用 cad 0.11.30。无须启动 CAD 服务。只读 STEP，输出完整原始测量与绑定。不会安装软件或运行用户文件里的命令。
- 不带 --run 时需要把同一姿态与工艺下的 report.parts[id].dfm 引用放入案例的该零件。独立导入器提供 file、sha256、source_sha256、rotation、material、nozzle_mm、layer_mm、build_mm、engine。先核源布局、工艺、旋转和原始测量的摘要。变更设备工艺或几何后重新核对绑定，缺失按 unknown 处理。哈希用于检出变化，不证明记录来源真实。

## 可选的 STEP 截面与重复件

设置案例顶层 `probe_fits: true` 后，check 对每个 pair 和 chain 接口核验 features。pair 的两项按孔、轴排序，part 和 mm 与 parts 和 values_mm 对应。例 `{"part":"hub","axis":"Y","span":"X","center":[0,-21,66],"mm":4.34,"hole":true}`。center 为总装坐标，span 是横截面的量测方向，axis 为轴线。chain 用 `{"part":"seat","axis":"X","center":[20.35,0,50],"inside":1}` 表示边界和进入实体的方向，inside 可为 1 或 -1。内核在边界两侧各偏置 0.008 mm 检查外与内。边界不符为阻断，缺少探针或运行环境为未核，相关打印件均暂缓。尺寸链表达式仍由设计端给出，探针只抽查所选点，孔距另按两对中心计算。

同一作业内可将重复件的 `dfm.definition_id` 指向原实例。须有原始记录的 binding 且两者 STEP 摘要、材料和摆放相符，打印参数须匹配。路径和连接仍按每个实例重算。

## 闭环扩展

在 case 根对象添加 [closure](closure.md)。旧调用无需迁移。启用后旧版平面 DFM 报告须提供原工单的只读引用和摘要，或在对应方向上重新运行。平台应保存经批准的原始任务与只读快照。文件哈希只检验一致性，不能证明记录来自授权操作者。

## 输出

读取 trial.json 中的 stage、system_blockers 和 assembly_preview_only，再查看每步的 preview_only 与 reasons。某步因缺证或阻断只能预演时，后续步骤沿用该限制。该机制不提供任何设备运行权限。hold 仅列出暂缓的定制件，库存总成受阻时该表也可能为空。

- plan 和 check 均输出 design.json 和 edits.json。前者提供库存锁定、设计范围和逐接口预算。可给 brief 指定 split、pose、sequence、return_if，分别记录构型的分件、摆放、安装和退回条件。preserve 为需保持的功能或视觉特征，required_fits 对应独立的必查接口清单。使用 --previous 跟踪设计变更。计划阶段只声明的改动仍需绑定实体复查。

- report.json 记录五问、输入、逐项证据、改动依赖和复查任务。make / fit / insert / retain / operate 独立取最严重状态，blocked 优先，其次 unknown、warning、pass。查看 counts 防止遗漏警告。defect_removed 只表示上一项具体冲突已消除。缺证据与未执行的项目不能算通过。
- check 同时写出 trial.json、bom.csv、actions.csv、samples.csv。按材质分组的是 DFM 候选，原始包只作引用。hold、display、stock 分开。复核真实预设后再生成可执行文件。检查时填写 case.samples 数组，每项包含 id、part、feature、scope、nominal_mm、measured_mm、accepted_mm（上下限数组）。scope 取自本轮 samples.csv，绑定配置、材料批次、几何与方向。不同条件的观测不自动转移，偏差越界会返回设计。禁止把个别量测自动当成整机补偿。
- 平台可将 plan、check 封装为任务。按 revision 存储输入、报告及外部依赖；由平台控制调用权限和重试预算。其他工艺通过 machine.process 分派，未支持的工艺不得用 FDM 代替。

新版可用[装配标定与工艺记录](gauges.md)将量规数据加入设计前试算和生成后的实体复核。
