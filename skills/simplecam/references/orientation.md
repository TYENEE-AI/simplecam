# FDM 打印方向与完整复验

给指定定制件寻找方向。Text-to-CAD 负责几何测量，SimpleCAM 负责姿态绑定、筛选、复验和建议。CAD 端 保管工程几何，Genovate 及设计者声明外观和功能面方向，SimpleCAE 判断工况是否适用。当前服务不修改工程、安装位姿或打印盘，也不会把工艺测量当成强度验收。

## 调用

在案例的 `closure.orientation` 中声明目标。下例中的 ID、面积、轴向约束均为演示假设。输入文件是单件 STEP，`rotation` 为文件局部坐标到打印坐标的右手 3×3 旋转，层法向为打印坐标 +Z。范围、轴向和工艺阈值应由实际需求确认。

```json
{
  "parts": {
    "guide": {
      "faces": {"finish": {"axis": [0, 0, 1], "z_range": [0, 1]}},
      "loads": {"traction": {"axis": [1, 0, 0], "max_abs_z": 0.25}},
      "min_bed_mm2": 30,
      "max_support_mm3": 400,
      "max_height_mm": 80,
      "support_free": false
    }
  },
  "rechecks": 2
}
```

默认只回放证据。上面的对象还需测量并在相应零件下写入返回的 `evidence` 引用。可以在项目中用独立 Python 脚本导入已安装的模块，显式调用。放入不同修订的独立目录，保留原文件。已经授权外部计算的 Python 调用者也可在 ctx 置 `orientation_live=True`，仅当缺引用时计算。案例 JSON 本身不具备此权限。

```python
from pathlib import Path
import sys
sys.path.insert(0, "scripts")
from simplecam import orientation, capability
from simplecam.common import key_by_id, read, save

path = Path("case.json").resolve()
case = read(path)
job = path.parent / "jobs" / "pose-r1"
ctx = dict(root=path.parent, out=job, parts=key_by_id(case["parts"]),
           profile=capability.profile(case["machine"])[0])
settings = case["closure"]["orientation"]
for i, (key, opt) in enumerate(settings["parts"].items()):
    opt["evidence"] = orientation.measure(ctx["parts"][key], ctx, job / f"source-{i}.json",
                                          rechecks=settings.get("rechecks", 1))
save(path.with_name("measured-r1.json"), case)
save(job / "orientation.json", orientation.analyze(case, ctx))
```

测量依赖现有 Text-to-CAD 解释器，可设置 SIMPLECAM_CAD_PYTHON。回放需要 NumPy。记录文件含原始候选和完整结果，引用含 file、sha256、engine。检查当前 STEP 摘要、实例、原方向、层高、喷嘴、材料和批次、设备模式、可用范围、打印板及预设摘要。变更后需重新测量。摘要不能证明文件来源，勿接收未经核对的第三方判定。

## 筛选规则

- 始终复验现有方向。按引擎候选排名取能放入设备可用包络的其他方向，数量上限 rechecks 取 1 至 32，默认 1。备选旋转左乘原姿态，先恢复上游舍入误差导致的正交性损失。只有原 STEP 的同一快照经完整定向 DFM 复验后，才参与比较。只筛选未复验的姿态列入 unchecked，不能视为通过。
- 方向约束对局部轴归一化后取打印 Z 分量。faces.*.z_range 为带符号区间，loads.*.max_abs_z 限定载荷轴的绝对层法向分量。它们是外部声明的几何朝向约束，不直接估计层间强度或受力极限，也不从法向推断支撑与外观面的实际接触。约束过严或缺可行解时回到设计端。
- 指定约束中的面积与体积单位为 mm² 和 mm³。support_free 为真时禁止产生正的支撑体积估算。候选评分不抵消超包络、壁厚错误、指定阈值或轴向违规。当前模型按直接贴床判断。没有平面接触、候选有接触但复验为零、部分结果缺失时保留未核。筏层与支撑工艺要另核首层铺丝。
- `parts[id].checks` 为完整复验结果，`current_plus_z` 为现有方向。单个备选被拒绝不改变现有方向状态。只在结果有效的集合内比较支撑体积、支撑接触面积、构建高度和贴床面积，前三者越小越好，后者越大越好。新增或增加某类工艺警告不算支配。非支配集列在 pareto，折中关系交给设计者。
- `proposal` 只在当前方向被阻断或有无新增警告的严格改进时提出，不会自动应用。当前方向证据未核时先补证据。采用建议前必须检查方向相关的材料与载荷假设、支撑可拆性、配合与装配、首层和真实切片。保持独立的物理验证记录。
