# 概念阶段的尺寸与受载约束

在 `concept` / `decide` 的原始规格中补充下列字段。保留构型、接头、装配路径、制造包络和候选预算。所有输出均是待复核方案。历史 1.1 工单按原搜索重放。若要采用新约束，使用原规格的副本重新选型并重新签发。

## 一个参数关联全部使用点

```json
{
  "variables": [{
    "function":"carrier", "name":"opening", "limits_mm":[4.31,4.55],
    "fit_ids":["site1","site2"],
    "uses":[
      {"fit":"site1","feature":"left","surface":"inner","datum":"axisL"},
      {"fit":"site2","feature":"right","surface":"inner","datum":"axisR"}
    ]
  }]
}
```

- `fit_ids` 是该变量使用点的完整清单。每个 ID 都要出现在选中方法的 `synthesis.interfaces.<接头>.<方法>.fit_ids` 里，数量与 `quantity` 一致。参数必须属于 `pair[0]` 的定制接收端。标准件不可改。合并后同名变量有歧义或任一使用点消失都会淘汰该组合。
- 分别求功能授权、每处接收端设计区间、尺寸链和传动上限的交集。直接复用 `synthesis.fit_window`、`fits.interval`。空交集提供下限和上限各自的来源、差额及回改方向。候选标称值回写所有共用配合，并重算肩部止退。缺公差或者原变量缺少绑定时不向 CAD 下发可能冲突的标称尺寸。新旧方案的范围与签发依据应留档。
- 可选 `uses` 必须覆盖全部位置。工程工单由 CAD 端 绑定 `dfma.drivers` 和 `fits[].parameter`，沿用 `coordination.graph`，重新核对基准、特征、工作面、使用集合、尺寸一致性与授权。概念映射不给自动编辑权限。未声明的跨零件等式、装配变形和相关误差需另行审查。

## 双扁传动

```json
{
  "domain":{"transmissions":[{
    "id":"driveA", "diameter_fit":"round", "flat_fit":"flat",
    "max_backlash_deg":22, "increment_mm":0.02
  }]}
}
```

使用同一接收端和标准轴上的两处配合声明。圆孔用固定 `inner_mm`，扁宽必须关联功能变量。也可用 `max_rim_travel_mm` 和 `output_radius_mm` 限制轮缘空程。允许额外传入 `working_clearance_mm`。复用 `drive_plan.objective` 和 `transmission.flat_window`，在全部使用点的交集内选满足同一增量的最小尺寸。若连续区间有解但制造增量取不到值，返回 `drive_step_empty`。工程工单沿用同一 ID、目标与配合，补全轴端、啮合、轴向窜动、工作位置等。概念阶段不能推断实际啮合、承载或扭矩合格。

## 从载荷到备选结构

```json
{
  "loads":[{
    "id":"push","target":"guide","direction":"+X","N":1,"limit_mm":0.5,
    "failure_mode":"bending","surface":"pad","state":"operate",
    "path":["joint"], "source":"owner requirement", "max_abs_z":0.25,
    "method_limits":{"joint":{"connector":{"max_N":0.75,"source":"owner limit"}}}
  }],
  "domain":{"sections":[{
    "load":"push","surface":"pad","span_mm":24,"width_mm":10,
    "depth_mm":6,"wall_mm":2,"styles":["web","ribbed","box"],
    "E_MPa":2000,"source":"example assumption"
  }]}
}
```

- `path` 从目标出发，依次经过接头，不允许断路或成环。省略时若声明 `interface` 则只跟踪该接头，其余情况列出相邻接头并要求确认力路。不会臆测并联载荷比例。接头随方法分派止退、滑移、根部弯曲、回弹或剥离核查。
- 有来源的层法向绝对投影上限和接头输入力上限可剪枝。来源由设计责任方核实。没有限制时，法向力和所需刚度只供比较。沿层法向的外力分量不等于层间应力。改变工况、方向、截面或接头会更新受影响的复核任务。
- 可选 `sections` 枚举等厚平条、居中工字筋和薄壁箱体。用相同端部横向力、悬臂长和挠度限值比较所需弯曲模量 `F L³ / (3 I δ)`。几何体积按截面积乘长度计算。可选的模量假设必须注明来源。排序代价为 `layer_force_N`、`section_shortfalls`、`section_volume_mm3` 和 `required_E_MPa`。可用 `priority` 明确偏好。近似截面仅作早期分支比较。局部实际朝向和布置、各向异性、薄壁失稳、接触、动载和疲劳都需要单独复核。缺少受载面或失效模式会保留待确认项。
- 先做外形尺寸必要条件检查。Genovate 复核保留区和布局，CAD 端 定位截面并重建 CAD，SimpleCAE 核对力路与工况。SimpleCAM 不直接改变几何或宣布载荷通过。预算耗尽标 `bounded`，此时无候选不代表整体无解。

方法参考 liu-1101B/dfam-print-design-skill 的功能与力学优先顺序。利用现有姿态、接头枚举、尺寸链、回差和来源绑定工具，未引入新的建模、优化或力学求解器。
