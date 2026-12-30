# 运动间隙与误差预算

先按[运动副](kinematics.md)定义检查行程，提供带摘要与总装位姿的 STEP。只有明确标识 geometry 为 box 的长方体可用 aabb_mm 当实体。再按[制造与受载](coupling.md)声明要计入的变形。下面是 case.codesign.travel 片段，数值均为演示，单位 mm 与度。

```json
{
  "minimum_mm": 0.05,
  "relative_offset_mm": 0.05,
  "mesh_allowance_mm": 0.01,
  "size_model": "face",
  "parts": {
    "arm": {
      "surface_mm": 0.10, "runout_mm": 0.02, "warp_mm": 0.04,
      "backlash_deg": 0.15, "pivot_mm": [5, 0, 2], "axis": [0, 0, 1]
    }
  },
  "require_deflection": ["arm"],
  "refine_levels": 4, "refine_samples": 5001,
  "enforce_budget": true,
  "sensitivity": [
    {"id": "larger_position_error", "parts": {"arm": {"position_mm": 0.03}}}
  ]
}
```

## 计算方式

- 总装零位的旋转轴、枢轴和杆长决定角误差的最大位移。每件累加 surface_mm、网格留量、runout_mm、position_mm、warp_mm、backlash_deg、tilt_deg 和变形。角误差按 2r sin(θ/2) 计，最多按 180°，回差用到轴的最大包围半径，倾斜用到支点的距离。几何及接口吻合才从固定壳体分出外露轴。需要单独给轴误差时用“实例::接口”作键。
- 未指定 surface_mm 时取 machine.tolerances 中的 printed 或 stock。默认按表面偏差处理，打印件有 face 时取 face 与尺寸偏差一半的较大值。只在已证实同心直径模型时用 centred_diameter 将尺寸偏差折半。相对定位只扣一次，缺省取设备的 offset。未给表面或相对偏差会进入待核。其余可选误差未给时按 0 试算。不得把默认值当成设备实测能力。
- 真实首件、翘曲、偏心及预紧所致位移，需要在相同工艺与装配状态下量测或分析，再显式给定包络。仅一条样本不自动校准整机。deflection_mm 与有效工况位移取最大值，多个可同时叠加的效应请另按合成工况输入。require_deflection 中缺少直接输入及有效仿真时保持未核。局部静力位移覆盖整段仅为情景，独立测量与仿真不要重复计入。
- 每对的 residual_mm 等于采样最小名义间距减两件误差、相对偏位及 minimum_mm。远处用包围盒下界和搜索截距，capped 为真时不能将其当成精确间距。before_deflection_mm 可追溯变形的影响。非负附加误差情景列入 sensitivity，仅复用原运动，不改变主判定。变更名义几何、轴线或运动关系必须重算。
- 逐段位移上界 L 累加双方平移与转角扫过的弧长。距离从两端的变化之和受总路程限制，端点间隙为 g0、g1 时，全段下界至少为 (g0 + g1 − L) / 2。适用时取更紧的固定方向分隔下界。interval_lower_mm 已扣预算，worst_interval 给出最弱区间。结果限于指定运动、封闭离散几何及声明的误差上界，不能据此证明原曲面、弹性接触或未建模部件无干涉。
- refine_levels 默认 0，可设 1 到 12。仅对 between_samples 的未决段补中点并重解运动，同一轮共用补点网格，只复查未决对。保持原网格的位置和关节相位，发现改变即停止并待核。每轮总点数不超过 refine_samples，默认 10001，最大 100001。超限保留待核。初始采样量在 motions[].pair_poses，附加工作量、停止原因和网格摘要在 refinement。细分是间隙计算的局部复核，动力和原始运动记录仍按原网格计算。

## 读结果

| 分类 | 工程含义 |
|---|---|
| bounded | 该对在给定网格和预算下有正的全段下界 |
| nominal_intersection | 名义网格有正交量，提供 hit 的输入位置和体积，阻断并回查实体 |
| budget_exhausted | 采样余量不足，默认警告。enforce_budget 为 true 时阻断。先区分配合面与避让面 |
| between_samples | 采样有余量，区间未证实。提高预算、缩小检查段或提供更紧上界 |
| missing_inputs | 补充偏差或必要的变形资料 |
| rigid_interface | 共刚体组名义相对姿态不变，安装配合、防松和预紧另查 |
| mesh_only_contact | 同动件的参考 STEP 复查未见正交量，保留接触核验 |
| nominal_thread | 同动件螺纹包络有独立装配记录，仍需核实牙形、啮合和锁紧 |

仅遍历至少有一方运动的实体对。排除展示件和同一采购件分区产生的内部切面，保留清单与分区依据。固定件之间、螺纹旋入、弹性卡扣、实际保持力需回到装配与受载检查。未声明的运动自由度不在检查范围内。
