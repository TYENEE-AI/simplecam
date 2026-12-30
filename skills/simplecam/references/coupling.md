# 制造与 SimpleCAE 联动

在 `check` 的 `case.codesign.coupling` 中声明材料、载荷与支承。检查时重算质量、重心及行程内的重力和外力做功。已有证据按来源、数值有效性和工艺适用范围复核。缺证时输出待求解请求，检查本身不会启动外部程序。

## 质量、重心与驱动

下例只表达格式，数值均为演示假设。键 `lift` 对应 `kinematics.motions[].id`，`spindle` 对应该运动内明确的旋转副。

```json
{
  "density_g_cm3": {"polymer": 1.2},
  "gravity_m_s2": [0, 0, -9.80665],
  "mass": {
    "body": {"solid_fraction": 0.83, "source": "Measured effective volume fraction"},
    "fastener": {"mass_g": 4.3, "center_local_mm": [0, 0, 12.5], "source": "Measured sample 3"}
  },
  "drives": {
    "lift": {
      "joint": "spindle", "efficiency": 0.8, "drag_Nmm": 3, "limit_Nmm": 50,
      "forces": [{"part": "body", "force_N": [0, 0, -2], "point_mm": [0, 0, 80]}]
    }
  },
  "checks": []
}
```

- STEP 必须与实例摘要一致，采用实体体积和总装坐标下的质心。另支持显式实心世界坐标盒 `geometry: "box"` 与 `aabb_mm`。质量按 mm³ × g/cm³ × 等效实心比 / 1000。整体拼装的质量汇总仅覆盖计入实例。缺失的运动质量使驱动需求保持未核，不按零处理。
- `mass[id].density_g_cm3` 可为单件指定密度。`solid_fraction` 默认为 1，不能将切片填充率直接代入。皮层、支撑和各处的材料分布会改变质量与重心。使用实测质量时，给出来源和局部坐标下的重心。重力方向默认总装世界 −Z。
- 各位置用运动变换作用于初态质心与外力作用点。每段按虚功原理求外力沿位移的做功，再取负值，除以驱动坐标增量。旋转坐标用弧度，输出 N·mm。直线坐标用 mm，输出 N。额定值、摩擦项分别使用 `limit_N`、`drag_N` 或 `limit_Nmm`、`drag_Nmm`。坐标默认为独立变量 q。机构使用从动角描述行程时，明确指定驱动副 `joint`。外力方向在世界系保持恒定，作用点以零位世界坐标给出并随零件运动。
- `peak_mean` 是各段做功商绝对值除以效率再加恒定阻力后的最大值。记录最不利段、步长和符号。该值不是瞬时上界。粗采样、非单调传动和奇异位置需要细分，零驱动增量拒绝给出扭矩。水平面内运动可能全程重力做功为零，仍需另计摩擦、夹持载荷、惯性和撞击。超限阻断，限值未知保留未核，未超限也仅为条件筛查。

## 刚度与变形

每一项 `checks[]` 需要独立的 `id`、零件 `part` 和 `condition`。若已有明确的单实体 SimpleCAE 静力工况，调用下面的 Python 接口提取声明。调用时从技能目录把 `scripts` 放入 Python 搜索路径。

```python
from simplecam.common import read, save
from simplecam.cae_job import condition
c = read("case.json")
c["codesign"]["coupling"]["checks"] = [{
    "id": "bending", "part": "body",
    "condition": condition(read("local-static.json"), read("region-rules.json"),
                           "Rigid bore fixture with a transverse load on the end face.")
}]
save("case.json", c)
```

`condition.model` 使用 SimpleCAE 2.0 线性静力字段。提供带来源的弹性材料 `material`、`loads`、`supports`、`mesh`、`probes`、`criteria` 和 `conditions`。接口通过 `selector.type = interface`、`selector.name = interface.<name>` 关联。力用局部坐标总力向量 `total_force_n`，支承用 `dofs`。至少三级递减网格并满足 SimpleCAE 的细化要求。`criteria.max_displacement_mm` 为正位移上限，空 `criteria` 只作读数。条件筛查不可把未经验证的物理条件置为真。`condition.regions` 按 SimpleCAE 的 `simplecae-region-rules-1.0` 给出命名面及预期数量，`condition.basis` 说明力流和假设。接触、预紧、疲劳、复合材料与非线性需另行建模。

## 显式调用流程

1. 运行 SimpleCAM 的 check。读取输出目录的 `coupling.json`。缺少或不再适用的工况写在 `requests`，请求文件位于 `cae/`。当 `stage=define_conditions` 时先补全条件再重新检查。
2. 在装有 build123d 的解释器中从技能的 `scripts` 子目录运行以下准备命令。仅访问可信本地工程。默认使用主目录下的 `.codex/skills/simplecae`。通过环境变量 `SIMPLECAE_HOME` 和 `SIMPLECAE_PY` 指向可信安装和解释器。命令行和求解器路径不由案例文件提供。
3. 查看生成的 `interface.json.binding-preview.png`、`boundary/preview.html`、`case.json` 和 `plan.json`。核实模型、力方向、约束、数量、单位和预算后，使用准备命令输出的摘要执行第二条命令。每次使用新目录。求解成功退出仅表示生成了结果，工具故障及无效分析均不能用作合格证据。

```text
python -B -m simplecam.cae_job prepare <request.json> <fresh-directory>
python -B -m simplecam.cae_job solve <fresh-directory> --preview-sha256 <digest> --budget-seconds 450
```

4. 把该目录 `evidence.json` 内容赋给**对应** `checks[i].evidence`，再运行 `check --previous`。它绑定接口、结果、报告与信号。旧版 SimpleCAE 同源任务可以经显式审查后用 `cae_job.bind(original_request, interface_path, review_path)` 导入，保留求解时原始条件。严禁为旧结果重签新条件。摘要只检查一致性，不提供来源真实性。

几何摘要、总装位姿、打印朝向、材料与批次、单件工艺、机型预设、声明的质量模型及静力工况参与适用范围摘要。另可在 `coupling.process` 填入切片预设摘要等额外条件。变更后生成新任务，保留旧数据。读取 `changed.mass_g`、`changed.drive` 和 `changed.reanalysis` 核对受影响项。独立的机构重力计算不自动替换 FEM 工况里的局部力，实际工况改变时需明确提供新载荷。环境变化使材料假设不再适用时也要重选材料，重复求解相同的均质参数不能证明 FDM 各向异性。

## 边界与数字结论

输出 `checks[id]` 标明最后一级位移、位置、判据、源摘要、网格级数和整体结论。仅数值门槛合格的同源静力结果才能产生 `deformation_mm[part]`。至少需要三档网格、末两次位移与探针收敛、力矩平衡及小响应检查。多工况取同件最大值，任何必要工况缺证则整件撤回变形额度。无阈值的有效读数保持 unknown，只能作为变形情景。将 `travel.require_deflection` 设为这些实例 ID，在全行程中按单件位移幅值进行相对空间扣减。不同位置同时发生峰值仅是保守假设，不保证真实全行程覆盖。材料、输入、位置、支承、传动负载、切片、实装和耐久需分别验收。

## 由已完成的位移场复算方向界

可在 closure.intent.fields 按原 checks 的 ID 传入 part、scope_sha256、result_sha256 和各级 levels。fieldbound.py 验证同一任务的网格、位移、输入、单位、姿态、独立求解文件与范围。对满足约束的 C3D10 单元，利用二次 Bernstein 控制点计算横向、轴向与合位移的模型上界。若选取局部区域，还需证明其覆盖整个目标特征，并保留其他材料的全局预算。只支持参考系投影轴在运动中不变的情形。细化不足、输入缺失或工况不匹配时回到原预算或待核。没有新增载荷求解或材料实测，不能升级工程验收状态。详见[设计契约](intent.md)。
