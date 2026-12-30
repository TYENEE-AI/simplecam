# 按需专项标定

沿用 [原来的圆孔与双销试片](gauges.md) 及其录入页。这里为其他工艺问题生成独立试验任务。原试片的直径和中心距数据不会推导出桥接、胀脚、薄壁或寿命结论。专项任务使用单独的 JSON 表单和库目录。

## 从哪里开始

1. 在 plan、设计端 preflight 或 codesign 输出中查看 process_tests.json。自动请求按材料、工艺、轴向和试片参数归并。先看关联零件、功能与失败代价，优先验证风险最高的少数级别。没有明确用途的项可以保留为候选。
2. 对照 sources 选取几何目标，另存该项的 request 为 request.json。核实图纸与功能要求，填齐 missing 和 acceptance，确认所有默认试片尺寸。支持多级测量，每轮用同一个工艺。不能把自动候选直接作为已验证的设计下限或上限。
3. 生成工单。CAD 端按 order.json 的局部毫米坐标读入几何，打印朝向绕 +Z 旋转 axis_deg，局部 +X 指向角从设备 +X 逆时针量起。每个级别生成一个试片定义，至少布置三份独立实例。切片由工艺端完成。保留相同方向、材料与条件，通过逐层预览确认实际待测特征。禁止支撑、修削或改变待测特征。
4. CAD 与工艺负责人填写 receipt.template.json，另存 receipt.json 并逐件关联 STEP、盘上对象编号和旋转后包围盒左下角 plate_xy_mm。填写相对于回执文件的文件名和 SHA-256，包括该盘实际 .gcode 或已切片 .3mf。文件校验只确认字节一致。负责人另需确认几何、配方和实际沉积，不能仅凭文件扩展名勾选。每一盘使用单独的工单和回执。
5. 使用 process-bind 输出绑定回执的空白 observations.json。实测后逐项填写并使用 process-record。再通过 process-library 汇总；仅可用真实已完成的人工记录更新能力库。未完成的回执、缺失读数、重复对象、同批不同记录或已变化的输入文件均会中止录入。

~~~powershell
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" process-plan request.json --out batch
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" process-bind batch/order.json batch/receipt.json --out batch/observations.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" process-record batch/order.json batch/receipt.json batch/observations.json --library capabilities
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" process-library --library capabilities
~~~

以自己的项目目录为工作目录。process-plan 要求空的输出目录。process-bind 只写新文件。命令不连接打印机。每个打印盘使用固定的 device_id 和唯一 run_id；同一盘不同位置反映盘内差异。跨批记录由固定工艺参数和实际设备身份分组。

## 六类任务

各类均由 [专项试片目录](../assets/process_tests.json) 指定测量字段、几何参数、单位和操作说明。默认参数为筛查原型尺寸。几何、量具、误差、阈值及实际可试性由相应负责人核实。关键配合需另做首件复查。

| family | levels | 实测与边界 |
|---|---|---|
| bridge | 两锚固面间自由跨距 mm | anchor_a_mm、anchor_b_mm 为两侧落脚长度。核对实际路径方向和支撑。比较最大下垂上界与 max_sag_mm。 |
| overhang | 底面与水平面夹角 °，开区间 0 到 90 | 按原斜面法线量偏差，比较 max_deviation_mm。平顶需另核桥接与支撑。 |
| foot | 竖直通孔标称直径 mm | 两方向量首层和中段孔径，取径向侵占量的较大非负值，比较 max_radial_growth_mm。已含实际切片补偿，不能重复扣减。 |
| horizontal_bore | 水平通孔标称直径 mm | 局部 +X 为孔轴，按实际 depth_mm 测横向及竖直净径。比较最大直径偏差上界与 max_diameter_error_mm。 |
| wall | 竖直薄壁标称厚度 mm | 局部 +X 为长边。沿长度与多个高度取最小实测厚度，下界不得低于 min_actual_mm。断续缺线记失效。 |
| snap_cycle | 正整数循环次数 | 用夹持梁与位移限位夹具，以局部 +Y 规定挠度循环，记录完成次数和静置后的永久偏移上界，比较 max_set_mm。破坏或未达目标记失效。卡合、拔出力、整机可靠性需另证。 |

公共条件 scope 至少含 process 为 fdm、model、device_id、nozzle_mm、layer_mm、material、lot、conditioning、environment、plate、nozzle_c、bed_c、flow_ratio、speed_mm_s、fan_pct、support 为 false 及 preset_sha256。speed_mm_s 和 fan_pct 指该特征处的速度和冷却。多档速度、复杂风扇、方向性或环境差异请用额外的 scope 字段记录。整份 scope 参与匹配，缺失或不一致不得合并。

工单中的 levels 是要验证的实际级别。每个试样使用独立 id。repeat 缺省 3，同一盘每级 3 至 30 个。parameters 只接收当前试片族的几何与试验字段；可以从目录获得默认值。acceptance 只允许一个该族定义的数值，需由功能要求推导。自动识别的无支撑桥接优先使用真实桥接路径的跨距和锚固量。其他几何候选需由切片复核。带支撑预设的试验候选标为 unsupported_alternative，更换策略后需要重新确定工艺。

## 回填与判定

- 记录量具标识 instrument、分辨率 resolution_mm 和包含读数误差的绝对误差上界 uncertainty_mm，确认工艺一致、试片冷却、未经返修、量具归零。origin 为 observed，程序只核对来源声明与文件一致性。保留原始数据与操作记录，切勿把软件样例改作实测。
- 每条试样填 defect 布尔值。失效时必须说明 reason。无法读数的位置保留 null，失效仍计入判定；卡扣中断需保留实际完成次数。读数必须落在仪器分辨率上。一般上界加一个绝对误差，最小壁厚下界减一个绝对误差。首层孔口取 max(0, (中段直径 − 首层直径) / 2 + 误差)，两个方向取大。每个级别有一件失效就不能获得正面结论。
- 能力记录追加到 capabilities/process-observed。process-library 复算所有观测，按设备、批次、环境、工艺、几何参数、方位和级别保留最不利值及失效，不能在多盘中任选最佳一盘。未测级别不插值。只接受本版工单及模板。版本变动时应另存旧库并经验证迁移。
- 库里显示的 accepted 对应当时的验收条件。当前设计用自己的要求复核相同级别的历史测量与全部失效。只作为局部筛查，无权降低既有设计要求或改变机器设置。

## 供 Agent 平台接入

在 case 顶层添加 process_tests，字段为 library（相对 case 的路径，设计端 preflight 可用绝对路径）、inventory_sha256（process-library 当前返回值）、targets。库更新后需重新确认并绑定。尚未建立库时可略去前两个字段。每个目标需以下输入。

- id、part、feature、owner 标识目标、零件、局部功能特征和确认适用性的人或设计端。request 为同族单一级别工单，包含完整 scope、axis_deg、parameters 与 acceptance。part_sha256 为对当前整个零件记录调用 common.digest 得到的摘要。
- 设备应声明实际 device_id；零件应明确 material、lot、conditioning、process_scope_sha256 = digest(request.scope)。源资料缺少批次时保持待核。设计端负责确认局部路径和试验几何适用于该功能位置。
- 建模前声明 planned_plate、planned_preset_sha256 以及 support 为 false。实际生产盘绑定后，目标还需 plate_sha256 = digest(生产盘记录)。逐件核对 STEP、STL、打印方向、预设、输入盘与实际切片。仅支持单料无支撑，几何或条件改变需重新绑定。

process_tests.bindings 保留来源、最不利 bound_mm、试样记录和单项状态。首层孔口与水平孔分别给出只考虑径向净胀量或直径偏差的 screening_bore_mm；不能替代整条公差链。缺失同级证据生成 unknown 与试验需求；有失败或余量不足生成 warning，CAD 需复查。试片满足标准只表示该局部观测 pass。要求中可通过 rulebook.required 选择 process_test.<family>，其中 feature 对应目标 id。

## 增加试片族

在目录中声明 family 的几何参数、测项和判据，在 process_orders.design 增加受控几何操作，在 process_records.measure 明确保守误差传播和方向，必要时调整归并比较。再给 process_tests.analyze 增加缺证触发器，提供合格、失效、漏测和跨工艺拒绝测试。不要按作品编号选择试片或套用上游经验值。
