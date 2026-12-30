# 从功能间隙反推可制造尺寸

把功能目标写进 case.dfma，在选方案和参数时复核。交给 CAD 宿主的只有可改的原参数及共同区间。下列三个入口可分别启用。

|工单字段|前置输入|导出后检查|
|---|---|---|
|transmissions|扁宽、直径、端隙、最低啮合、角度目标|[整段截面与装入退路](drive_section11.md)、角向空程、重合和相位|
|loaded|导向配合、直线运动、受载件的工程任务|[局部受载公差](loaded11.md)、全行程最小单侧余量|
|learning|目标直径间隙、试片和工艺标识|[实测参数建议](learning11.md)、同批范围、实物试配冲突与复测任务|

### 传动工单

以下为接口示例。应用按真实设计指定数值，缺少上限时只比较改善量。

```json
{
  "dfma": {
    "transmissions": [{
      "id": "shaft-fit", "hub": "gear", "shaft": "motor::output", "motion": "spin",
      "diameter_fit": "D", "flat_fit": "F",
      "min_overlap_mm": 3.8, "end_float_mm": 0.10,
      "max_backlash_deg": 25, "working_clearance_mm": 0.02,
      "output_radius_mm": 12, "torque_Nmm": 8,
      "optimize": "minimize_backlash", "increment_mm": 0.02
    }]
  }
}
```

- 扁位宽度沿两平面的法向。孔轴同心、双扁对称且倒角不侵入有效工作段。直径 D、轴扁宽 F、孔扁宽 H 满足 F ≤ H < D 时，两方向间角度为 `2 × (acos(F/D) − acos(H/D))`。输出以度为单位，轮缘空程为半径乘弧度。夹紧、过盈和自由转动分开返回。额定扭矩只生成名义单点力参考和 SimpleCAE 的待算条件。
- 正负尺寸误差为独立的总直径或总宽度限差，已包括形状影响。松侧采用小轴、小扁宽、大孔扁宽，紧侧采用大轴、大扁宽、小孔扁宽并扣双倍偏心量。两组装配上下限、径向工作余量、最小啮合与最大角度分别核验。只有表面误差而没有总宽度证据时保留条件性结论，不可把面误差直接当作直径误差。非圆轮廓不能套用圆孔标定。
- optimize 授权优化目标，increment_mm 为以零为起点的候选尺寸步长。通过 [驱动特征表](loop10.md) 声明孔扁宽的所有受控使用点、范围、owner、complete 和 auto。可行域为空、共用点缺失、未允许自动变更或无改善，均不写 CAD。未指定 max_backlash_deg 可生成减小空程的候选，验收状态仍为 limits_required。端隙是宿主输入，保持力和实际端隙需验证。
- 凸多边形的名义初筛可调用 transmission.polygon(pin,opening)。点列以转轴为原点、逆时针排列。逐顶点对边界半平面解首次越界角，返回正反止点和接触边。工单用 profile.kind=convex_polygon，并给 pin_mm、opening_mm。只支持几何初筛。齿面啮合、键槽、柔性联轴器、滚动摩擦、接触疲劳和实物扭矩不在此解的范围。

### 接入

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" plan case.json --out jobs/plan
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" adapt case.json --source transmissions --out jobs/request
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" codesign revised/case.json --previous original/review/report.json --out jobs/review
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" study original/case.json --review original/review --settings checks.json --out jobs/study
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" trial-scope revised/case.json --fit bore01 --out jobs/scope
```

study 的 checks.json 只写启用的三个字段，省略外层 dfma。它验证已有签发、输入、阶段文件和制造引用，保留原设计身份，结果仅供比较。新设计把设置写入 case.dfma，用新版工单封存。

adapt 重新计算工单，只编译新请求。source 也可选 learning。输出目录须为新目录，存在 candidate.json 时仍需模型所有者重建。平台可以直接调用以下函数。

```python
from simplecam import adapt
result = adapt.run(case, new_directory, exporter, root=input_directory,
                   source="transmissions", collect=collect, previous=previous_report)
```

exporter(order, folder) 遵循 intent.build 接口，消费工单 parameters 并在 folder 内返回新原生文件和 STEP 引用。collect(candidate, directory) 由宿主收集变更后的工艺、实测和工程证据并返回该版工单。每次调用限一次独立重建，保留父版。不得复用已失效的实物、载荷或切片引用。尺寸回读、实体、装入、运动、载荷和切片应使用本次导出的数据。geometry_improved 只说明对应几何和回差预算改善。remeasure 需要独立实测。检查 blockers、regressions、未决项和新证据后再决定取舍。所有分支均无实物放行权。

Genovate 负责造型和构型。SolidCraft 负责实体、驱动参数和重建。SimpleCAE 负责边界条件、求解和力学验收。SimpleCAM 消费这些证据、核算工艺窗口与装配要求、给出约束和退回原因。切片与发机由宿主控制。
