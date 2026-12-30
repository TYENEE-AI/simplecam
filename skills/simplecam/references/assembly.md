# 装配输入与证据边界

在 `case.assembly` 中分别声明装入动作、连接和使用动作。几何均用 mm 和总装坐标。动画帧适合表达动作意图，不能替代装入和止退证据。以下局部样例以有间隙的滑块为例，连接长度由设计端另行提供。

```json
{
  "moves": [
    {"method":"base","ids":["guide"],"waypoints_mm":{"guide":[[0,0,0],[0,0,0]]}},
    {"method":"rigid","ids":["slider"],"waypoints_mm":{"slider":[[0,0,30],[0,0,0]]}}
  ],
  "precedes":[[1,2]],
  "links":[{"id":"end-stop","parts":["guide","slider"],"kind":"seat","engagement_mm":1.2,"min_engagement_mm":1}],
  "required_motions":["travel"],
  "motions":[{"id":"travel","axis":"X","required_range":[0,6],"waypoints_mm":{"slider":[[0,0,0],[6,0,0]]}}]
}
```

## 装得进

- `moves` 按最终安装顺序列出所有实例，恰好各一次。`base` 是首个基准件。其他方法有刚性平移 `rigid`、整组供货 `stock`、紧固 `thread`、弹扣 `snap`。一个主动作可含一层 `prep` 工作台预装，组内成员须完整，工作台从空集开始。主步骤先后约束 `precedes` 以 1 起算。建议次序需要重放复查。
- 每个实例的 `waypoints_mm` 表示相对终态的平移偏置，须从可进入的位置出发并在零偏置结束。同组逐段同步。标定的整组供货在 `supplied` 中提供实例 ID 数组的数组，组内成员必须是标准件。没有供货依据的零件须补内部安装过程。
- 提案阶段每件给出 `aabb_mm:[[xmin,ymin,zmin],[xmax,ymax,zmax]]`。明确为实心轴对齐长方体才标 `geometry:"box"`。其他包围盒重叠给待核。实际 STEP 优先，零件需有 `file`、`sha256` 和刚体变换 `matrix_mm`，检查环境应能导入 build123d 和 OCP。
- 每段用相对速度连续筛查已装件与同组移动件。STEP 候选按中点实体距离与半段行程比较，距离足够则排除整段。遇正公共体积记录时间比例与体积。在分辨率、求值预算或内核能力不足时保留待核。几何共面、零隙、摩擦、连续转动和手部空间均需另查。轨迹起点已进入已装件整体包络时，补充外部接近过程。
- 在每个螺钉的 `links` 中声明 `bolt`，或在零件声明 `requires_tool:true`。用 `tools` 按实例给出批头直径 `diameter_mm` 与全程同轴通道最小直径 `access_mm`，两者需来自实际工具与通道测量。该简化判断限于同轴直通通道。非直通或遮挡情形需要独立包络报告。换刀后重查，禁止按零件名推断工具尺寸。

平移扫掠另有一条适用条件。若运动实体的曲面均为沿行进方向的圆柱，其余面为平面，检查初始实体与各朝前面的挤出体，保留通孔和盲腔。也可交换相对运动的双方。记录中的 swept_common_mm3 是扫掠体与障碍的交量，区别于单姿态的 common_mm3。其它几何仍按距离界细分。零相对速度只核静态交量。总装矩阵需先满足 1e-8 以内正交归一和正向要求，再消除数值残差带来的微小比例因子。

## 固得住

每个 `links` 条目使用唯一 `id`、成员 `parts` 和 `kind`。止退 `seat`、螺纹 `thread` 或弹扣 `snap` 需要有效咬合 `engagement_mm` 与功能下限 `min_engagement_mm`。螺纹给出实际 `bolt`，可包含 `nut`。杆端露出长度不能代替有效螺纹咬合。弹扣另需压入变形 `deflection_mm`、有依据的允许量 `allowable_mm` 和回弹核实 `springback_verified`，`snap_parts` 指出动作中实际变形的零件。根部应力、寿命和保持力另交分析或试验。

无连接 `none` 按失败处理。胶接 `adhesive` 须说明 `exception` 和 `surface`，仍保留警告。仅有连接方案文字可用 `other` 与 `retention`，保持待核。系统还会从全体功能件独立核查连接图，孤立分组需补关系。连通只能说明记录覆盖，无法证明连接强度。

## 动得了

按功能需求列出 `required_motions`。原生平移轨迹从零偏置起，按 `waypoints_mm` 与其余零件复核。需要行程检查时给出 `axis` 与 `required_range`，取首个运动件沿轴的偏置范围。锁紧后最小游隙使用 `clearance_mm`，功能下限使用 `min_clearance_mm`。保留负值和零值以暴露夹死。

旋转或耦合动作可导入离散样本摘要。提供 `id`、`parts`、`samples`、`conflicts`、`layout_sha256`，宜附 `scope` 与实际覆盖的 `actual_range`。冲突按失败处理，无冲突仅表示采样范围内未发现问题，仍提示复核全行程与受载使用。

## 导入外部装入证据

可选 `evidence` 仅适用于已有分步检查、可查原始记录的适配器。导入前，校验源报告、几何与总装矩阵、步骤和各工具的原始绑定。将 `moves`、按实例的 `sha256`、检查数 `checks`、`issues`、`contacts`、`group_checks`、`driver_checks`、`driver_diameter_mm`、`compliant_insertion` 编入报告。各主动作及预装动作均须有同序的分组记录，记录主步骤号、预装子步骤号、已装数、移动数、同速与对向组合数、工具包络及未测库存总成标记。

调用 `assembly.layout_digest(parts)` 绑定实例、几何及位姿，填入 `layout_sha256`。最后由 `assembly.report_digest(evidence)` 生成 `report_sha256`。这些校验用于检出输入漂移，不提供来源真实性保障。更新几何或轨迹时须重新检查，禁止仅重签旧记录。外部回放不会重新计算所有几何，预装、数量、工具覆盖、抽查接触及姿态版本均另行核对。
