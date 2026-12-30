# 制造与装配闭环

平台保存每个版本的 case、STEP、已批准的工艺、原始测量记录和输出目录。每次计算使用新的目录。哈希只比对内容，原始数据和执行器由平台管理。SimpleCAM 不运行 case 里的脚本，不修改原 CAD，不启动求解器或打印机。

## 谁负责做决定

- Genovate 与用户声明功能、外观面、活动范围和不能动的边界。SimpleCAM 在 plan 给出设备包络、连接区间、分件和装配入口问题。
- SolidCraft 或其他 CAD 所有者提供稳定实例、局部坐标和几何，明确可以改哪个参数、相应配合的灵敏度和允许改动的空间。它负责生成独立工程和定向制造文件。
- SimpleCAE 负责载荷、材料模型、边界条件和解的有效性。SimpleCAM 检查证据与版本是否匹配，按声明方向预算受载余量。改变承载实体、材料、装夹或层向后检查 [受载请求](coupling.md)，不得沿用失效结果。
- SimpleCAM 读取几何和制造证据。Text-to-CAD 提供定向 DFM，实际切片交给 print3d 和对应设备预设。试片、试装和实物功能各需独立记录。

## 配置

在原有 case 根层加入 closure。以下示意启用部分项。省略的项会列入 scope.checks_not_requested。启用后会同时运行装配规划、运动学、受载及行程。计划阶段可先给出连接计算参数。

```json
{
  "closure": {
    "contacts": {},
    "localcheck": {"parts":["guide"],"grid":16},
    "connections": {"specs": {
      "anchor": {"length_mm":[9.9,10.1],"stack_mm":[[3.9,4.1]],
        "end":"blind","female_thread_mm":6,"hole_depth_mm":[7.8,8.2],
        "min_bottom_mm":0.5,"tip_mm":0.4,"min_engagement_mm":3,
        "available_lengths_mm":[6,8,10,12]}
    }},
    "calibration": {"targets":[{"part":"guide","feature":"shaft-seat","metric":"diameter",
      "axis":"Y","nominal_mm":6.5}],"min_specimens":3,"apply_conservative":false}
  }
}
```

- [方向](orientation.md)在真实 STEP 上测候选，保存当前基线、复核预算与未查部分。对旧式无内部 binding 的报告，dfm.archive 用 file、sha256 指向改动前已存档的原工单。若没有可信归档，重新运行定向测量。不能将新外层声明当成旧证据。
- [局部抽查](localcheck.md)按网格和方向测平行表面弦长、分层起始及移除方向。[功能面](contacts.md)在行程坐标下输出匹配结果、适用范围与三维见证。[切片](slicing.md)按盘回读。
- closure.json 提供任务摘要、未解决阶段、版本差异和 CAD 请求。每个阶段另有带 case 和结果摘要的 JSON。用 report.json 的 codesign.artifacts 核对。没有匹配的测量时返回 unknown。新版本风险按对象、检查规则、局部特征和数量比较。历史风险消失只记 requires_recheck。

## 连接与退件

connections.specs 以 assembly.links 的 id 为键。长度单位 mm，力 N，模量 MPa，应变无量纲。区间写为 [小,大]，无偏差的量可用数值。所有数值由设计者、供方或试验提供。

- thread 从承压面累加 stack_mm 各层，减 recess_mm。穿孔板仍计厚度。lead_mm 为接收牙入口偏移，female_thread_mm 为有效牙长，tip_mm 和 unthreaded_mm 为无效端。blind 需 hole_depth_mm 和 min_bottom_mm，through 可给 max_projection_mm。输出最坏啮合、底隙、可用长度区间和匹配库存。对有螺母的装配提取同轴圆柱的名义重叠。几何重叠不能代替牙长、扭矩和防松。
- snap 以单臂矩形等截面悬臂作筛查。输入 beam_mm、thickness_mm、deflection_mm、allowable_strain，可给 strain_factor、width_mm 和 modulus_mpa。仅长厚比至少 5、挠长比不高于 0.1 时使用小挠度近似。用 engagement_mm 减 set_mm 检查 min_engagement_mm。输出根部应变、所需梁长、厚度上界及可选端反力。端反力不能作为拔出力。insertion_verified、springback_verified、retention_verified、release_access_verified 与 evidence_id 为外部验证声明，记录原始试验，执行者确认层向、圆角、循环寿命和拆解条件。胶接需声明 exception 和 surface。
- 可为连接提供 paths 数组。检查形如 {"kind":"withdraw","part":"guide","offsets_mm":[[0,0,0],[0,0,25]]} 的解锁后退出路径，其他件留在装配位置。驱动工具用 kind=driver、step 从 1 起，envelope 为工具在锁紧位置的装配坐标 STEP 实例或实体盒，offsets_mm 从外部到零，按该主步骤结束的已装集合扫掠。检查刚性平移，受压状态、旋拧扫掠及手部空间须另交证据。详见[装配](assembly.md)。

## 有限改版

以下授权示意只允许在局部盒内从一个止挡去料，调整一个长度。增量、响应和目标由 CAD 端确认。目标对象必须属于给定行程和可变实例。

```json
{
  "repair": {"parameters":[{
    "id":"extension","parts":["stop"],"value_mm":6,"range_mm":[5.8,6],
    "increment_mm":0.05,"zone_mm":[[-5,-5,5.8],[5,5,6.01]],"mode":"remove",
    "fits":["axial"],"fit_gains":{"axial":[0,1]},
    "responses":[{"motion":"feed","pair":["stop","guide"],"gain":-1,"minimum_mm":0.02}]
  }]}
}
```

把 repair 放在 closure 内。每个响应 gain 为单位长度改动对采样剩余间隙的有符号影响。fit_gains 列出相应尺寸链 values_mm 每项的有符号变化率。没有变化的尺寸链可用空 fits。mode 取 remove、add、reshape。离散搜索半径最多 10000 步。受限参数仅提供最小步长可行提案。实际采样余量须达到目标，整个区间须有严格正下界。未授权、未知、不可行、已满足时都不会执行 CAD。

平台把技能的 scripts 加入 Python 搜索路径。调用一次只验证一个参数，需预先配置可信 CAD 回调。若有多个提案，用 parameter 显式选择。对外发布或合并另走原工程审批。

```python
from simplecam.iteration import cycle
result = cycle(case_path, review_dir, new_empty_path, rebuild, parameter="extension")
```

new_empty_path 必须尚不存在。rebuild(case_copy, job_copy, work_dir) 在新目录写单实体 STEP、原生文件，与受影响盘及 STL。返回以下字典。所有 ref 为包含绝对 file 和 sha256 的对象。

```python
{"geometry":{"stop":step_ref},
 "fits":{"axial":{"values_mm":new_values,"features":new_probes}},
 "plates":{"plate1":{"input":plate_ref,"stls":{"stop":stl_ref}}}}
```

未涉及的 fits 或 plates 可传空字典。回调用 job_copy["next_mm"]，应独立核对 CAD 参数、关键截面和工程重开结果。SimpleCAM 仅接收白名单内容，保留原姿态、库存、设备、动作、功能和阈值。使用双向实体差复核局部变化、重做 DFM 与配合探测，复跑各阶段。数值噪声为 1e-6 mm³。发生新增风险、行程覆盖丢失、未达标或运行失败时 iteration.json 记 rolled_back。输入仍是活动版本。verified_revision 只证明限定的版本改动和目标复核，未决问题仍在。整机输出须重新导出。一个调用只有一次尝试。外层任务按请求摘要去重，预算耗尽或无新证据时停止。

## 首件反馈

以 calibration.json 的 targets 为待测清单。先补齐设备序号 device_id、喷嘴、层高、plate、preset_sha256、材料、lot、打印姿态和特征，记录调湿条件 conditioning，重新生成 scope_sha256。把独立读数文件的 file 与 sha256 填到 calibration.source。示例一条读数仅用于说明格式。

```json
{"schema":"simplecam.observations/1","readings":[
  {"id":"r1","specimen":"coupon1","measured_mm":6.45,"instrument_uncertainty_mm":0.02,"scope_sha256":"从同工艺目标复制"}
]}
```

metric 为 diameter、face 或 position。默认每组至少 3 个独立试片，单个试片的重复测量不能冒充独立样本。输出中位偏差、观测范围和最大绝对偏差加量具不确定度。apply_conservative 为 true 时只扩大对应实例的 travel 预算，采用保守表面偏差，位置误差另计。相同工艺以外的样本不迁移，不自动减小公差、不替换已有首件验收，也不把样本极值当成批量保证。
