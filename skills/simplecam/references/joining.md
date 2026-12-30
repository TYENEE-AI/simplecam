# 装配选型与标准接口

先逐个连接判断两件在使用、装入和维护时如何相对运动，再比较方案。SimpleCAM 给出选择顺序、排除依据、待补证据和成品尺寸边界。实体修改交给设计端，强度、应力、疲劳和非线性回弹交给 SimpleCAE。实际保持力、工具操作、胶接耐久性仍需代表件验证。

## 怎样读结果

`joining.json` 中每条 `decisions` 对应一个连接记录。未定义连接的零件仍由[装配覆盖检查](assembly.md)处理。按下列顺序阅读。

1. 看 `selection.method`、`reason` 和 `priority`。默认先评估一体成型、弹性卡接、旋转卡口、独立连接件或止口、螺纹紧固。可用 `joining.priority` 对这五项重新排序，不得跳项。已有合理接口缺证据时优先复核原方案，有相对运动时优先考察保留行程的连接件。
2. 看 `selection.disposition`。只有声明条件齐备才列为 `candidate`。若为 `conditional`，按 `pending` 补证后再决定。若为 `map_members`，先找出另一端。若为 `redesign`，回到结构设计。单件止退备注可能用相邻连接给出排查顺序，不能由此确认可拆卸、可合并或必须胶接。
3. 看六个 `alternatives` 的 `excluded`、`needs` 和 `next`。当前连接被阻断时即使另有候选，原问题仍保留。核对 `checks` 和上层装入、运动、工艺报告。任何一路的条件通过都不授权生产。
4. `requests` 中的 `lower_mm` 是成品最小值，留空的上限代表尚未确定。设计端还要考虑负偏差、相邻间隙和可调范围。多件均可改时用 `slot_part`、`guide_part` 或 `hardware.part` 指定归属。标准件不进入修改队列。若无可行值，重新比较连接件、止退和装入次序。

## 输入

自动读取 `assembly.links`、`closure.connections.specs`、配合、运动和工具结果。在 `joining.interfaces` 下按同一连接 ID 补资料，保留原成员、连接类型和紧固件。概念阶段也可单独登记接口，填 `parts` 与可选的 `kind`。选型记录不能代替实际装配步骤。尺寸用 mm，区间给出计入公差后的最小值和最大值，单值表示本轮按该值计算。以下片段的数值和证据仅作输入示范。

~~~json
{
  "joining": {
    "interfaces": {
      "cover-latch": {
        "parts": ["cover", "body"], "kind": "snap",
        "relative_motion": false, "serviceable": true,
        "self_locating_required": true, "self_locating": true,
        "lead_in_mm": 0.6, "misalignment_mm": 0.45,
        "error_proof_required": true, "reverse_possible": false,
        "arm_count": 2, "arm_travel_mm": [0.6, 0.6], "deflection_mm": 0.6,
        "slot_part": "cover", "slot_mm": [0.88, 1.12], "slot_margin_mm": 0.12,
        "beam_mm": 20, "thickness_mm": 1.5, "allowable_strain": 0.015,
        "engagement_mm": 0.6, "min_engagement_mm": 0.3, "evidence_id": "fixture-only",
        "facts": {
          "layer_direction_ok": true, "snap_space": true, "entry_access": true,
          "springback_verified": true, "insertion_verified": true, "lock_verified": true,
          "retention_verified": true, "release_access_verified": true
        }
      }
    }
  }
}
~~~

上述两臂同步向同一净槽运动，所需槽宽至少为 0.6 + 0.6 + 0.12 = 1.32 mm，现有最小值仅 0.88 mm。若设计步长 0.05、负偏差 0.12，则可复核标称 1.45 的方案。异步动作请分相位计算，单臂请写 `arm_count: 1`。按[连接计算](closure.md)的小挠度边界核查每臂，用最大端移、最薄弱层向许用应变和回弹后咬合量。导入量指横向捕捉范围，需覆盖最坏错位。防错要求另查反向装入。工具路径受阻优先于静态净宽或手填可达声明。

### 按接口补证

`facts` 内用布尔值表示有依据的判断。缺证据时省略，填假表示明确不满足。[连接目录](../assets/joining.json) 的 `methods.*.requires` 列出各方法基础字段。还需注意下列条件。

- **一体成型**需要同材、连续实体、无分离维护和相对运动。按拟定姿态报 `combined_bounds_mm`，同时确认合体后可制造、支撑可取出、其他件仍能安装、功能面保留。库存件不可合并。滑动、转动或不同动作的证据优先于手填静止声明。
- **机械连接**涉及库存件需 `stock_preserved`，涉及运动需 `preserves_motion`，可维护件需 `release_access_verified`。卡扣、卡口及声明 `vibration` 或 `lock_required` 的机械连接都需 `lock_verified`。旋转卡口另查转入空间和终点止挡，螺钉另查头下承压、批头路线与有效啮合。
- **胶接**仅在五个替代方法分别有排除依据时进入候选。人工排除须填 `owner` 和 `excluded` 中各方法的具体原因。还要确认无相对运动、无需分离维护，记录 `surface`、`exception`、`owner`、`bond_process`、`bond_test_id`，确认材料兼容、可施胶、可固化、试件结果及 `no_squeeze_interference`。库存件另需 `stock_bond_permitted`。已有胶接的 `assembly.links` 上也要保留作用面和理由。允许必要胶接时仍保留人工审核警告，禁止时填 `adhesive_allowed: false`。

## 可选的装配操作比较

用 joining.handling.steps 按真实顺序列出操作。每步填唯一 id、连接 link、工具 tool 和工件朝向 fixture_pose。徒手可明确填 hand。可在 handling 下给出 max_tool_changes、max_turns 两个非负整数目标。结果只对该操作表统计相邻工具切换与翻转。缺少标识只报告已能确定的下界，不从螺纹直径推断工具。超出目标提示重排，不能越过装配先后、运动与可达性约束。

## 规格、柱座和孔轴

在项目目录执行 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" hardware` 可查看离线数据、单位和来源。下列片段放入相应接口的 `hardware`。示例试装范围和偏心是假设值，不能作为本机标定。

~~~json
{
  "part": "body", "thread": "M3", "pitch_mm": 0.5,
  "insert": "RX-M3x5.7", "thermoplastic": true, "depth_mm": 6.7,
  "pilot_mm": [3.98, 4.02], "qualified_pilot_mm": [3.95, 4.04],
  "qualification_id": "fixture-only", "boss_od_mm": [7.4, 7.6], "eccentricity_mm": 0.08
}
~~~

- [公制粗牙螺距](https://www.tissenbach.com/en/tools/threads)与 [ISO 273 通孔公称值](https://cdn.standards.iteh.ai/samples/8249/1499a931691544b1935937354a5b8a41/SIST-EN-20273-1996.pdf#page=8)分别供核对螺距、选择通孔目标。仅对螺钉穿过的光孔声明 `through`、`clearance_hole_mm` 和 `series`（默认 `medium`）。同径匹配只生成 `thread_references`，不推断实际牙型、有效啮合或嵌件型号。
- [ruthex RX 热熔嵌件图纸](https://www.igo3d.com/mediafiles/Sonstiges/Ruthex/ruthex_Datenblatt_RX-Serie.pdf#page=1)按型号查座孔、深度与最小壁厚。示例的偏心后净壁为 (7.4 − 4.02) / 2 − 0.08 = 1.61 mm。按 1.6 mm 壁厚要求，最小成品外径为 7.38 mm。若另有 `required_wall_mm`，取较严值。图纸标称孔径不能给出设备的合格窗口，需同工艺试装记录覆盖该目标，并另验抗拔、抗扭和热影响。
- [ISO 286 孔轴偏差参考表](https://mlc.org.uk/guides/iso-tolerance-fits-chart)仅供明确要求 H7/g6 或 H7/h6、直径大于 1 且不大于 18 mm 的接口。填 `hardware.fit` 下的 `class`、`nominal_mm`、`hole_mm` 和 `shaft_mm`。对照成品区间，不预设打印机能达到该精度。
- 工单可在 `joining.catalogue` 追加新 ID。自有 `sources` 提供 `title`、`revision`、`reference`，`threads` 和 `inserts` 按目录同名结构引用来源。新版本另取 ID，不覆盖内置数据。报告保留目录摘要，试验编号由提供方负责核实。
