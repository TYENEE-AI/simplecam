# 装配试片与制造能力记录

这条通用路径针对 FDM 单件圆孔、圆销和同件双孔或双销中心距。设计端给出几何与适用范围，切片端记录实际配方和回读，SimpleCAM 生成测量任务、校验读数、保留制造能力并影响局部预算。原 observations/1 与 calibration.targets 路径继续支持实物首件，不能把同一条记录重复计入两种路径。

## 文件流

```text
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" gauge-kit layout.json profiles.json --out pack --hole 4
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" gauge-form pack/kit.json --html pack/index.html
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" calibrate pack/kit.json measurements.json --library capabilities
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" gauge-library --library capabilities
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" plan request.json --out jobs/plan
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" codesign case.json --out jobs/current --previous jobs/prior/report.json
```

1. 在生成 CAD 时声明测量基准、方向和试配顺序。由宿主用 gauges.seal(kit) 生成 simplecam.gauges/1 的 kit_sha256。核对几何、工艺、盘和预切片摘要。原生模型和生产项目留在各自工具的控制范围。
2. 模板页面的四种量规为 A 双孔、B 双销、C 递增的通孔阶梯和 D 单销。尺寸与位置来自布局。与工单和切片文件放在同一目录。支持随工艺更换设备和耗材，另存一份工单。其他量规族可以换表单，复用测量、验真与预算引擎。
3. 同一物理打印盘使用同一 run_id，不同打印盘按新批次创建。浏览器单独导出 simplecam.measurements/1，草稿不入库。CLI 以可信工单重算所有数值，只接受 complete、observed、同工艺且确认项齐全的记录。来源依赖操作者确认。文件哈希只能校验内容一致性。
4. 库中每条 simplecam.measured-process/1 存原始工单、读数和推导结果，按设备和 run_id 生成文件名。同版重复提交幂等，不同内容冲突时停止，保留原始读数并由操作者核实。库按同一工单和 scope 分组，跨次统计按各测点最大观测偏差合并。将记录接入具体工单时传入全部适用的 records，避免挑选较好的样本。
5. 在 case 顶层添加 metrology，原 case 及 CAD 回执保持不变。plan、intent.preflight 和 codesign 在尺寸预算之前加载证据。实际输出见 applied-gauges.json、calibration.json、report.gauging 和 travel 各对。未匹配时保留原公差。不会改变切片补偿或自动授权生产。

## 更换设备、布局或工艺

- gauge-kit 接受 CAD 端布局与切片端材料配置。先在 pack 中放齐正式工程与预切片，再生成工单和离线页面。命令校验文件摘要与布局的一致性约束。切片端负责确认工艺匹配和几何回读，文件摘要不能替代几何回读。
- layout.json 声明 units、bed_mm 和 parts，单位 mm。每组四件，group 从 1 连续编号，type 为 A、B、C、D，分组凹点数等于组号。origin_mm 为打印板上包围盒左下角，size_mm 为包围盒尺寸。centers_mm、dots_mm 为局部 XY 坐标。另给出 thickness_mm、corner_mm、pin_height_mm、dot_diameter_mm、feature（hole 或 pin）与 diameters_mm。A、B 沿 Y 轴正向排列且等中心距，C 沿 X 轴正向至少三档递增，D 为单销。--hole 从 1 开始指定要量的 C 孔，省略时取倒数第二孔。--id 可指定量规族版本。导出时再次核对测量定义与图示。
- profiles.json 以工艺标识为键，值包含下述 profile 字段，以及 grams、seconds、support、project 和 sliced 的本地文件名、project_sha256。slicer 可选。每个 profile 对应同一版物理试片和布局。重切、更换预设、改变版次后需重新生成对应工单，旧记录留存。
- 其他族使用 gauges.seal、自有表单和相同的 calibrate、gauge-library。平台应筛选同 kit_sha256 与 scope_sha256 的全部记录，随 metrology.records 一起复算。校验和去重对设备别名和批次号敏感，要求稳定命名。

## 数据与计算

- kit 含 id、units 为 mm、specimens（至少三份唯一试件组号）、profiles、measures 和 tests。每份 profile 包含设备型号、process、材料、打印板、喷嘴、层高、preset_sha256 和 slice_sha256。额外保留原始工艺快照。
- 圆尺寸 measure 含 id、part、index、kind（bore 或 pin）、axis（孔销轴）、direction（测量轴）、nominal_mm、review_mm。相同直径部位至少取垂直于轴线的两个正交方向。孔距和销距分别为 bore_pitch、pin_pitch，axis 和 direction 为距向，ends 列两个端点该方向的 id。只接受同件、同直径且同向的端点。review_mm 是录入复核范围，不能充当装配验收公差。
- 表单保存设备别名、耗材批次、状态、量具、分辨率、误差上限和过程确认。samples 严格按工单 specimen 标识，mm 是数值表，fits 使用 blocked、tight、smooth 或 loose。手感仅作复核信号，顺滑档不自动成为 CAD 公差。无共同顺滑档、试配顺序反常等进入警告。
- 中心距等于最外跨距减去两个相应直径的平均值。若每个读数的误差上限为 u，中心距误差上限取 2u。直径偏差按实测值减标称值，汇总中位数、极差区间和最大绝对偏差加误差上限。只按同向匹配测点中的较大值扩大风险筛查，不能用极少试片缩小设计裕量。不同轴向、批次、材料、支撑和预设不可互换。实测不能证明批量统计保证。
- 对应直径的总偏差增量为 max(观测界 − 原打印总尺寸预算, 0)。一对的直径增量之和只加入其自身的配合。关联双孔以两端较不利者叠加独立孔距误差。运动径向预算按对称总尺寸取一半增量，偏心与原始位移项保留。适用条件见 [配合通道](intent.md)。

## 案例扩展

metrology 必须含 mode、owner、records、scope_sha256、targets。records 为 file、sha256 引用数组。owner 指设计方的测项适用范围审核记录。matched_lot 检查实际设备、工艺、批次和状态，process_scenario 仅对未来按该记录打印的场景试算，禁止冒充原件实测，simulation 仅接受隔离测试数据，不得发布到实测库。

每个目标由设计方核实为全圆通孔或实心圆柱后显式声明 eligible 为 true、fit、part、kind、nominal_mm、打印轴 axis、preset_sha256。尚未建模时需要 profile 为 round、零件 planned_plate、planned_preset_sha256、打印 rotation 和必要的 planned_layout_rotation。成品映射再提交 plate、case_sha256（去除顶层 metrology）、step_sha256、stl_sha256 和 slice_sha256。应用前校验装配逆变换、打印方向、布盘变换、孔距两端和文件版本。换件、换盘或换版后重新审核，不能沿用原授权。

若孔销轴线、端点身份、原料或加工状态存在差别，保留待核。没有针对盲孔底、带支撑圆孔、花键或非圆截面建立本套证据，不能用测量结果代替它们。继续验证尺寸、保持、传扭、强度、装配路径和首件。
