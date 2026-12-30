# 定向、去支撑与操作空间

在概念工单 `spec.process` 选规则，在 `case.dfma.process` 指定需要联合复核的工位、方向或清理工具。两者都可以单独启用。所有工具都是工单声明的外形包络。任何阶段都不会修改 STEP、自动换向或向设备发指令。

## 1　概念先筛，工程再量

```json
{
  "contexts": [
    {
      "id": "seat-1", "function": "foot", "feature": "seat",
      "axis": "Z", "failure": "oval_hole", "values": {"bore_mm": 4.0}
    }
  ],
  "requirements": [
    {
      "id": "bore-window", "metric": "horizontal_bore_mm", "limit": 5.0, "unit": "mm",
      "scope": {"process": "fdm", "material": "PETG", "feature": "seat"},
      "source": "synthetic-control", "version": "1",
      "severity": "blocked", "action": "保留孔径，尝试孔轴竖直的方向。"
    }
  ],
  "selectors": {"bore-window": {"failure": "oval_hole", "function": "foot"}}
}
```

上面的阈值只用于验证筛选机制。实际限值由设计责任人或已审核的制造记录提供。无实测数据时不要把经验边界当作设备标定结果。

- `process_design.bind(case, contexts, root, required=())` 读取已验签的 `rulebook` 生成概念输入快照。只选无项目件号的规则。原有 `requirements` 仍是业主要求。`records` 存放完整规则变更记录，只有 `active` 能生效。重复身份、遮蔽、无来源和无效签印会被拒绝。这里的 `required` 是必须命中的规则 ID，和工程侧 `rulebook.required` 的专项证据列表分开管理。
- `contexts` 每行关联一个可打印功能，可声明 `duty`、`assembly_mode`、`joint` 与 `methods`，后两者成对使用。方向优先从功能特征轴推导，显式轴必须一致。孔转为水平时可从 `bore_mm` 取得同一孔的尺寸。原规则的 `scope` 沿用规则库。可选 `selectors` 用失效模式、功能、来源或打印向上轴精确筛选，缺值保留待查。
- `concept.solve` 在排序前执行规则，硬冲突淘汰，警告或缺信息进入 `pending`。记录保存来源、阈值、单位、动作、适用与排除原因，并在 `dfam.handoff` 中交回 SimpleCAM。保留 `case.dfam` 后，工程规则沿 `bindings` 重新绑定具体零件与特征。无概念记录时，也可将规则配置直接放进 `case.dfma.process`，此时 `function` 填实例 ID，`axis` 用该件局部轴。不要两处重复声明。
- 评审时在 `rules.selection.process_selection` 查命中，按 `bound_id` 连接 `rules.decisions`。概念尺寸只证明声明满足窗口，最终判定仍需同名特征的量测。缺少特征证据时保持未知，不以整件极值替代局部值。活跃的尺寸约束继续走现有 CAD 参数区间求交。

## 2　装配工具

```json
{
  "poses": ["piece"],
  "tool_diameter_mm": 0.4,
  "tools": [
    {
      "id": "station-1", "after": "piece",
      "required_roles": ["driver", "counterhold"],
      "tools": [
        {
          "role": "driver", "origin_mm": [18,8,20.01], "axis": [0,0,1], "reach_mm": 50,
          "segments": [
            {"id":"bit","length_mm":18,"diameter_mm":6},
            {"id":"handle","length_mm":30,"diameter_mm":14}
          ]
        },
        {
          "role": "counterhold", "origin_mm": [18,8,15.99], "axis": [0,0,-1], "reach_mm": 50,
          "segments": [
            {"id":"socket","length_mm":8,"diameter_mm":8},
            {"id":"handle","length_mm":20,"diameter_mm":12}
          ]
        }
      ]
    }
  ]
}
```

以上是 `case.dfma.process` 示例。坐标为装配世界系，单位 mm。`after` 指主装配动作刚装入的一个零件 ID。若在工作台预装时操作，附上从 1 起的 `prep` 步号。检查按工作台或主装配实际在位集合进行，依赖已有 `assembly.moves` 和 `waypoints_mm`。无 STEP 时仅检查工具声明与组合，保留待核。

工具原点放在预定接合处外侧，轴是向外退出的单位向量，`reach_mm` 为直线进退行程。段按从尖端到手柄的顺序排列，用回转外包直径。系统检查每段的连续轴向扫掠、手柄接触、工具之间的同时占位和可行的先后顺序。没有豁免目标零件。接触或不足工位的 `clearance_mm` 均视为干涉。初始平面未越过实体包围盒时保留未知。默认同时需要驱动与反扭角色，实际采用夹具时显式声明所需角色与包络。每把工具至少两段，其中一段名为 `handle`。工位可附 `alternatives`，每项包含 `id` 和完整 `tools`。当前工具未通过时只提出可行替代。

本检查覆盖已声明工具的空间，不证明紧固件与刀头的配对、夹持力、人体操作舒适性或未声明的曲线进退。负载和扭矩交由 SimpleCAE 复核。

## 3　同件同工艺试切

1. 在 `closure.orientation.parts` 中为重点件绑定 `orientation.measure` 得到的候选及 B-Rep 复核。保留受保护面、受载方向和平台限制。将该件列入上述 `poses`。
2. 外部切片方分别生成原向与备选的单件试切盘。按 `case.process_trials[part_id][orientation_id]` 提供与 `closure.slicing.plates` 同构的盘，含显式预设、源盘、布局、STL、STEP 摘要和切片回执。原向键为 `current_plus_z`。生产图样作用域只用于沿用原始盘校验，试切没有投产授权。两盘使用相同设备、材料、完整预设和盘上附加转角。更换工艺另立对照。
3. 在 `process.checks` 中读取 `comparison`。逐方向重跑定向 STEP、切片回读、孔截面与材料路径、桥接锚固、层间连通和清理通道。未找到承托、需复核桥接、双端有锚点与支撑覆盖分别记录。抽样几何与路径会保留原行号或位置。备选要消除支撑且没有新增待核或工艺警告，耗材、时间、高度和贴床面积应不劣于当前可行方向。原向被硬约束淘汰时优先恢复可行性。所有申报工位通过后才提出换向，未消除的局部抽样问题随建议交回。审批前必须复核孔口、装配、受载和分件，换向后重新构建和切片。

## 4　去支撑

`tool_diameter_mm` 是清理探针有效直径，与紧固工具分开。旧工单中的同类限值取大值。对实际支撑顶层的抽样点，六轴射线按到网格的最小距离筛查，保留 0.05 mm 算法余量。样点位于近顶面，等径圆杆会受到尖端直径限制。射线受阻只说明该直线方式受限，侧向夹持和弯曲剥离要另查。缺工具、缺界面与有通路但未知能否剥离均保留未知。

如有同件实物剥离记录，给盘附 `peel[part_id]={file,sha256}`，记录包含 `schema=simplecam.peel/1`、`part`、`step_sha256`、`gcode_sha256`、`preset_sha256`、`actor`、`build`、`tool`、`lot`、`observation`、`tool_diameter_mm`、布尔 `removed_intact`。它是具名实物观察，摘要仅核对文件和构建关联。失败会阻止当前路线，通过只适用于该次记录且探针证据完整时的拆撑子项。不能外推其它批次，也不解除其余待核项。
