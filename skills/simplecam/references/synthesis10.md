# 接头尺寸与装配工作量

适用于 FDM 概念工单。首次出实体前即可在 [功能图](dfam.md) 的顶层追加下列字段。未声明 `synthesis` 时完全保留 0.9 的成本、排序与决定记录。默认用设备声明的偏差情景，实测适用范围和最终截面仍须在正式配合工单验证。

## 示例

以下是选项片段。将它与 [concept.json](../assets/concept.json) 的项目副本合并时，在 machine 增加 `"tolerances":{"printed":0.1,"stock":0.05,"offset":0.05}`，将 joint 的 access_mm 调为示例工装实际可用的 9 mm。原样例中 4 mm 开口会主动排除 6 mm 工具。示例尺寸和应变只用于测试。

```json
{
  "priority": ["operations", "holds", "tool_changes", "flips", "service_operations"],
  "synthesis": {
    "interfaces": {
      "joint": {
        "connector": {
          "quantity": 2,
          "fit_ids": ["site1","site2"],
          "fit": {"outer_mm":4,"inner_range_mm":[4.2,4.9],"min_mm":0.05,"max_mm":0.95},
          "stop": {"overlap_mm":0.8,"release_mm":1.5}
        },
        "screw": {"quantity":6,"tools":["driver","wrench"],"hold":true,"flip":true}
      }
    }
  }
}
```

`interfaces` 的键为功能图接头标识，第二层的键必须是该接头允许的分件方法。一个方法因尺寸矛盾被排除，其他方法继续参与。结果见 `options[].synthesis`、`eliminated` 和选定后的 `CAD 端.synthesis`。接头的 `pair` 按接收端、插入端排列。参与移动的一端由装配先后决定。进退向量表示从入口沿总装轴平移，并额外列出解锁场景。另验卡止、释放动作、手指、工具和拆卸的扫掠体。

## 配合与止退

- 配合参数均以全宽或直径计，单位 mm。插入端固定 `outer_mm`，接收端在 `inner_mm` 和可编辑区间 `inner_range_mm` 中二选一。库存接收端仅允许固定宽度。最坏紧侧扣除两端偏差和两倍中心偏移，松侧增加两端偏差，复用 `fits.interval`。缺少偏差时明确待核。单件预算不证明多孔同时装入。
- 示例的接收宽度可行域为 4.35–4.75，建议中值 4.55。若可行域为空，该方法产生 `fit_window`。可在 `fit` 同级声明 `fit_ids`。声明后每个接合位置对应一条唯一的正式 `pair` 工单，数量与 `quantity` 一致。接受端只能在授权范围内改值，插入端和上下限保持不变。若给出测点，两端与尺寸也要吻合。端点缺失或擅改边界触发 `dfam.fit_binding`。授权范围内的偏差不足走原有配合诊断和回改。未填 `fit_ids` 时只有候选估算，不建立正式约束。
- `connector.stop` 处理两件定制件的可拆横向肩。收口导向宽度和舌宽来自配合，单侧名义搭接量 `overlap_mm` 最坏要扣两侧偏差与偏心，释放空间 `release_mm` 应容纳最大搭接量。可另声明横向捕捉量 `lead_in_mm`。本例最小搭接 0.55，最小释放行程 1.05。CAD 端还需定肩厚、横向退出轴和工具位置，并验算承载与止退。

## 双臂卡扣

在 `methods` 中允许 snap 后，为该方法提供一对定制件的对称分叉截面。

```json
{"snap":{"quantity":1,"snap":{"stem_mm":4,"throat_mm":4.5,"hook_mm":0.65,"beam_mm":12,"slot_mm":2,"slot_margin_mm":0.15,"allowable_strain":0.02,"set_mm":0.05,"min_engagement_mm":0.15,"release_mm":1}}}
```

`stem_mm` 是两臂杆部合计外宽，`slot_mm` 为中心退让槽宽，`hook_mm` 是每侧凸出量。两臂同相压入，接收件喉宽为 `throat_mm`。由卡头总宽、喉宽、打印全宽偏差与偏心计算每臂最坏压缩量及回弹后的最低咬合。复用 `joining.flex` 的槽底余量和 `connections.snap` 的矩形悬臂估计。示例每臂位移 0.55，槽净余量 0.65，接收腔理论下限 5.6，需另加工作间隙。对极端材料或大变形工况交给 SimpleCAE。层向强度、反复拆装和实物回弹仍待核。任何卡扣尺寸建议均不得修改库存件。

## 非工作面屋顶

仅允许 `kind=roof`、`relief=true`、`functional=false` 且 `loaded=false` 的面。正好朝下、需要让位的摆向才应用。示例 `synthesis.roofs` 为

```json
{"foot/rib":{"span_mm":8.1,"angle_deg":45,"available_mm":4.2}}
```

坡度相对打印水平面。半跨乘最小坡度正切后按层高向上取整，得到对称尖顶的局部三点截面。0.2 层高下需 4.2 mm 高度。空间不足只淘汰该让位姿态。最小坡度须用同工艺试片验证，另核减料区剩余壁厚、工作面、切片路径和支撑拆除。

## 比较装配难度

`operations` 是每组放置一次加每个接合位置一次，`quantity` 是接合位置数量。多点一压卡紧也按位置计。工具列表表示同一次接合并用的工具，`tool_changes` 为前后不同工具组的切换次数。每批翻面 `flip` 计一次，每个需要临时扶持的 `hold` 位置计一次。未声明时默认一个位置、无扶持或翻面，螺钉默认一个批头。装配轴改变不会自动计作翻面。`service_operations` 将同一步的维修接口成组，逐组计算按装配逆序退到该步的放置和接合数量，再求和。它反映给定顺序的拆解工作量，只是初筛，未优化实际拆出路径、重装时间或工价。

完整验证运行 `python -B -X utf8 -m unittest discover -s tests -p test_synthesis10.py`。检查用例位于 开发仓库的 tests/test_synthesis10.py。
