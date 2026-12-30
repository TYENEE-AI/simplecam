# 0.9 统一前置检查与设计回执

[工单字段](intent.md) · [装配动作](assembly.md) · [测量授权](gauges.md) · [规则](rules.md)

## 三个入口共用同一组判据

- `plan` 为概念方案出报告。未绑定来源的库存件可参加概念试算，报告标记 `intent.stock` 待核。只有已声明 `design` 且库存件均有摘要，才写出可交接的 `design.intent.json`。每次使用新的输出目录。
- `intent.preflight` 在内存中运行同一套计划检查，还要求能创建正式工单。返回 `findings`、`edits`、规则与连接记录、试验建议、版次比较及工单摘要。有测量授权时还附 `metrology` 和 `gauging`。
- `intent.build` 重新计算前置检查。任何 `blocked` 都禁止调用注册的 CAD 导出器。标准件实体和设计来源在回调前必须存在且匹配。缺少代理、工具、工况或试验依据时保留待核项，允许继续出探索性实体。成功写出实体不表示能制造、能装配或可直接下发打印。

共用的检查包括设备、材料和制造声明、带公差的接口、接头与保持、预定装入路径、装配顺序、操作行程、外部问题、已配置的 DfAM 决策和版本要求。计划阶段不运行实体切片或 STEP 路径求交。只有两个代理都明确为实心 `geometry: "box"` 时，沿轨迹的包络交叠才可直接判为实体相撞。任意形状的包络交叠保持待核。缺少动作或路径也不能被视为已通过。

## 最小接入

以下代码供宿主调用。输入为现有 `simplecam.case/1`，`exporter` 是宿主登记的 CAD 回调。传入与案例相同的根目录，确保相对路径的实测文件、规则引用及库存件能被正确读取。

```python
from pathlib import Path
from simplecam import intent, review
from simplecam.common import read

def create(src, job, exporter, previous=None):
    src, job = Path(src).resolve(), Path(job).resolve()
    case = read(src)
    review.evaluate(src, job / "plan", "plan", previous=previous)
    screen = intent.preflight(case, root=src.parent, previous=previous)
    if any(f["status"] == "blocked" for f in screen["findings"]):
        return screen
    built = intent.build(case, job / "owner", exporter, root=src.parent,
                         previous=previous, plan=job / "plan/report.json")
    intent.verify(built, job / "owner")
    return review.evaluate(job / "owner/case.json", job / "check",
                           previous=previous, codesign=True)
```

`previous` 是可选的上一版报告路径，用于检查改版是否更换库存件、改变原功能或遗漏复核。与 CLI 的 `--previous` 使用同一份报告。给 `build` 传入本次同版 `plan` 时，计划报告必须完整、无阻断，且输入案例、设备和上一版报告摘要一致。更新几何代理、实测样本或制造需求后先重新计划。未传 `plan` 时仍运行全部前置判据，但不能声称已比对某份外部计划报告。

`bounds_mm` 为预定打印姿态下的声明尺寸，如提供则在定向 DFM 时按既有 0.05 mm 一致性检查核对。只有粗略空间时用装配坐标中的 `aabb_mm` 和构型代理，不要把粗估值填成实测尺寸。进入实体复核后须独立检查几何、运动、受载、切片和实物。

## 版次和实测证据

`simplecam.design/2` 将几何代理、包络、工具需求、供货组、操作动作、外部问题、运动版本、零件谱系与存在的顶层 `dfam` 一并纳入工单。导出器收到工单副本。它返回本次新目录内的定制 STEP 和可重建的独立原生记录，不得替换标准件或修改工单与预检结果。

`simplecam.export/2` 绑定工单、`preflight.json`、原生记录和各实例源文件。回执中的 `before_export` 表示在回调前完成前置检查，手工交接 `intent.publish` 仅标为 `at_publication`。旧 `/1` 回执只读核对历史绑定范围，`intent.json` 标为 `legacy_unbound`，不补签新一版的几何代理、外部阻断或计量结论。旧回执不能承载新 DfAM 决策。摘要只验证一致性，原始工单、报告与授权仍由宿主保管。

建模前的实测授权与影响值保留在预检文件中。新 STEP、装配和打印盘形成后，概念阶段的 `metrology.targets` 不再自动适用。新案例移除旧的活跃映射，先对照预检文件核对方向、材料批次、截面、预设和实物来源，再用新案例与新盘重新绑定。同范围目标未重现时 `calibration.rebind` 保持待核。未重绑前不得把概念阶段的试配预算当成实体结论。

## 复验

在包含 tests 的源工程根目录执行 `python -B -X utf8 tests/test_preflight09.py -q`。测试使用临时目录、合成几何与模拟计量记录，不改写真实样本或工程。覆盖中途相撞、装配成环、行程冲突、外部阻断、设备越界、库存锁定、相对路径、阶段调用次数、旧版回执、输入变化、实测预算影响及新实体重绑。
