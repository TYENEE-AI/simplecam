# 运动副与传动关系

在案例的 `codesign.kinematics` 中写入任务。可先不写 `motions`，读取候选约束与缺少的依据，再指定输入、从动关系、行程与必须运动的实例。求解器输出名义刚体运动，供行程容差和载荷分析共用。没有驱动指令下发功能。

## 从接口和实体识别约束

- `interfaces` 按**实例** ID 指向本地接口 JSON。可用路径字符串，也可用含 `file` 和 `sha256` 的对象锁定文件。默认读取实例的 `interface`，或库存件 STEP 同目录下的 `interface.json`。若接口来源不明，请先确认文件。路径相对案例目录。
- 接口文件用毫米制、零件局部坐标，必须有 `sha256.step` 与模型摘要一致。已有 STEP 时会重算其摘要。若接口文档给出 `id` 且实例有 `sku`，二者须一致。各接口在 `interfaces` 数组内提供唯一 `id`、`joint`（revolute 或 prismatic）、轴线外端点 `point_mm` 和外向 `axis`。未明示 joint 时可识别 rotary_output、double_flat_output 与 linear_output。局部方向只随实例旋转，点随完整刚体变换。
- `ports` 保存转换后的外露接口，不改库存 STEP。虚拟轴编号为 `实例ID::接口ID`。额外传递 `projection_mm`、`diameter_mm`、`collar_diameter_mm`、`collar_projection_mm` 及可用的扁位、额定扭矩和行程。端点须位于轴端，伸出量为轴端到壳体分割平面的距离。缺少几何边界时，后续几何检查可能不能拆出虚拟轴。
- `fits` 中的 pair 通过孔、销角色、截面中心、轴向和宽度方向区分旋转支承、槽内移动及轴端传动。槽的相对滑动方向为轴向与宽度方向的叉积。驱动销可以沿槽相对移动，而滑块本身沿另一方向移动。需要由固定导向或控制说明辨别这两者。
- `geometry` 取 true、false 或实例 ID 数组。无配合清单时默认从可用 STEP 查找候选，有清单时可列出需要额外检索的实例。需要 build123d 与 OCP。识别同轴内外圆柱面及轴向重合长度，半圆端配两侧相对平面可构成长槽。几何匹配默认使用 `axis_tolerance_mm` 0.02 和 `max_diametral_gap_mm` 1.0。它们只用于候选搜索和轴线一致性检查，不替代工艺预算。共轴的紧固孔、过盈面或装饰槽需要设计者区分用途。
- `candidates` 中的 geometry_only 仅说明名义几何匹配。约束来自配合声明或几何时均需确认活动件、方向与功能。未选择唯一轴线、接口文件过期或依赖成环时，保留 unknown，不任选一根轴。冲突的显式端口轴线、超行程或明确无解的机构标记 blocked。

## 一个带曲柄、滑块和随动标牌的例子

下例假设装配含 rotor、carriage、badge 三个实例，坐标单位为 mm。驱动角均用度。关节按依赖排序，行的书写先后不影响求解。

```json
{
  "geometry": false,
  "required_parts": ["rotor", "carriage", "badge"],
  "motions": [{
    "id": "one-revolution",
    "unit": "deg",
    "range": [0, 360],
    "samples": 181,
    "extra": [45, 135],
    "joints": [
      {"id":"shaft", "type":"revolute", "parts":["rotor"], "axis":[0,0,1], "origin_mm":[5,2,0]},
      {"id":"follower", "type":"prismatic", "parts":["carriage"], "axis":"Y", "driver":"shaft", "pin_mm":[12,2,0]},
      {"id":"label", "type":"fixed", "parts":["badge"], "parent":"follower"}
    ]
  }]
}
```

随动位移为 7 sin(q)，行程 14 mm。若旋转轴与电机壳体属于同一 STEP，可在轴关节使用 `"port":{"part":"motor","id":"out"}`，并将电机实例的接口文件列入 `interfaces`。shaft 的 parts 只列同行的刚性附件。电机壳体不应列进去。两个同轴输出端可用 `ports` 数组一起声明，显式 axis 确定正方向。未指明端口时，唯一与所选传动件配合的轴端可自动绑定。自由转动件可以指定 `unpowered:true` 禁用这项推断。

## 通用运动类型

每个 motion 的范围 `range` 为递增的输入坐标区间，`unit` 取 deg 或 mm，`samples` 包含两端。`extra` 可加入解析极值与接触附近的输入坐标。几何零位对应输入 0。每个关节具有唯一 `id`，`parts` 可列多个刚体同行实例，同工况内每个实例只能属于一个关节。`origin_mm`、`pin_mm`、`axis` 均在装配零位世界坐标下给出。方向向量采用右手定则，支持 X、Y、Z 正方向字符串。

| type | 输入 | 名义运动 |
|---|---|---|
| auto | 指定 port、fit 或唯一候选 | 选择轴线与类型。只有 STEP 几何支持时保持未核 |
| revolute | axis、origin_mm，或选中的接口和配合 | 围绕装配轴线转动。绝对轴向位置对同一直线的旋转无影响 |
| prismatic | axis，或引用唯一的滑动 fit | 沿给定方向移动。指定 driver 和 pin_mm 时，取驱动销相对初始位置的投影 |
| slot_rocker | driver、pin_mm、axis、origin_mm | 经过摆轴的直槽对准当前销心。取垂直于摆轴的有符号夹角并展开角度分支 |
| orbit | driver、pin_mm | 继承销心相对初始位置的完整平移，保持零位方向。values 给出偏移模长 |
| lever | driver 指向 prismatic，radius_mm、offset_mm、轴心 | 位移 s 转为 asin((s+offset)/radius) 减去零位角。使用反正弦主值分支，不能跨越死点 |
| fixed | 可选 parent | 跟随父级刚体。无运动父级时保持静止 |

- `driver` 是驱动坐标或销的来源。`parent` 是坐标载体，使用父矩阵左乘相对运动矩阵。销投影、摆杆、轨道平移及反正弦转换已在装配坐标求值，不能叠加 parent。若输出轴宿主自身在运动，必须指定宿主关节为 parent。
- 普通旋转或直线关节可用有符号 `ratio` 与输入 q 或 driver 标量坐标成比例联动。跨单位时显式填写比值，例为每度移动多少毫米。也可用单调递增输入的 `table` 直接定义分段线性传动，如 `[[0,0],[30,8],[60,2]]`。必须覆盖零位与全部请求行程，所有内部折点都会加入采样。表格、比例和解析销传动不可混用。
- `limits` 在输出坐标的每个采样位置检查上下限，不能证明两点之间一定没有越限。机械止挡、分支切换、摩擦、反向间隙、弹性和实际额定范围须另核。额定扭矩未知时不能按角度曲线推定有足够动力。

## 接口与连续位移界

`kinematics.analyze(case,ctx)` 返回 findings、ports、candidates、roles、joints、motions。每个 motion 的 frames 保存输入 q、关节 values、实体 transforms 和 port_transforms。矩阵按行记录，为总装零位点到当前世界点的 4×4 左乘变换。对局部 STEP 点先应用实例 matrix_mm，再左乘对应帧的变换。固定组不写入这两类运动矩阵。运动部件在 `motion.parts` 中只计真实实例，虚拟轴只用端口键。

`segment_bounds[i][实例或端口]` 对应帧 i 到 i+1。零位点距轴线的垂距为 r，无 axis 时改用距 origin_mm 的空间距离。路径总长度上界为 `translation_mm + angle_rad × r`，可以与相对体的路径上界相加。相邻两端的距离下界为 d0 和 d1 时，该区间的距离下界至少为 `(d0 + d1 - L) / 2`，其中 L 为两者总长度上界之和。对串联运动，父级角速度界乘以子级在区间内的最大可能外伸量，保留非单调位移的影响。缺少连续证据、分支无法判定或接近奇异位置时可返回 null，须细化或重新定义机构。

每个工况的 `motion.roles` 结合候选接触和该工况的运动定义标识壳体、输出轴、槽件、活动销、固定导向以及刚体随动件。没有运动定义的销只在当前工况下视作固定。角色用于辅助核对，不提供连接和止退证明。

该界适用于声明的理想运动与行程。候选几何、旋转身份和运动方程各自核对，未实测的花键、夹紧、打滑、柔性与动力学仍为独立问题。
