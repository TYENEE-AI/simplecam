# 制造与装配规则

## 从一条要求开始

在 [设计工单](intent.md) 形成前读取 [指标](../assets/rules.json)、[设备](../assets/bambu.json)、[连接与规格](../assets/joining.json) 和 [试验](../assets/process_tests.json)。也可用 CLI 的 rules、catalog、hardware 查看。目录分别保管判据、设备资料、紧固件图纸和试验定义。项目原则、特征身份和改动权限留在工单。本机实测另存，不回写通用目录。

以下为可加入现有 case 的示例。参数数值仅展示接口。若仅检查一个表面，去掉 whole_part，另用 sections 指定作用位置。已有实例须沿用原坐标、姿态、物料与库存身份。

~~~json
{
  "parts": [{
    "id": "pan", "material": "PETG", "stock": false, "assembly_mode": "separate",
    "duty": "bearing",
    "manufacturing": [{
      "id": "base", "metric": "floor_mm", "unit": "mm", "value": 0.3,
      "whole_part": true, "parameter": {"name": "BaseT", "limits_mm": [0.25, 0.8]}
    }]
  }],
  "rulebook": {
    "requirements": [{
      "id": "base-min", "metric": "floor_mm", "unit": "mm", "limit": 0.6,
      "source": "design brief", "version": "1", "severity": "blocked",
      "scope": {"process": "fdm", "part": "pan", "material": "PETG", "feature": "base", "duty": "bearing"},
      "action": "沿允许方向加厚，复核孔位和载荷"
    }],
    "required": [
      {"id":"edge-geometry","check":"dfm.local.section","part":"pan","feature":"edge"},
      {"id":"under-load","check":"cae.stiffness","part":"pan","condition":"bearing-load"}
    ],
    "sections": {"pan": [
      {"id":"edge","point_mm":[3,3,0.1],"direction":[0,0,1],"minimum_mm":0.6}
    ]}
  },
  "closure": {"localcheck":{"parts":["pan"], "feature_scan":true}}
}
~~~

- [preflight](../scripts/simplecam/intent.py) 与 plan 都会建议 0.6 mm。未测量的边缘和未提供的受载条件保留待核。把同一 condition ID 交给 [SimpleCAE 适配器](coupling.md) 的 checks，明确载荷、约束、目标与限值。位移不能证明疲劳或拔出强度。卡扣弯曲、孔边承压、销根过渡和受载间隙应分别定义关键截面和载荷试验。
- scope 支持 process、model、device_id、nozzle_mm、layer_mm、material、lot、conditioning、plate、preset_sha256、support、part、role、duty、assembly_mode、feature、direction。数值精确匹配，support 为布尔量。多个条件必须同时满足。已知不同的条件跳过，未知条件不能充当匹配。缺失的必需证据列为 unknown。原位打印 in_place_mm 必须显式选择 in_place，分件装配 separate 应走 [公差、配合与运动](assembly.md)。工况与特征由设计者提供，不从名称猜测。
- 判定方向由指标固定。min 对下限取最大，max 对上限取最小。每一项仍保留来源与结果。blocked 参与硬约束，warning 做提示。现有壁厚与底厚筛查分别使用两倍喷嘴径与两倍层高，属于本技能的保守项目约束。目录、外部 DFM、局部检查、设计输入和试片不得混为一个可替换数值。桥接几何跨距、实际沉积与无支撑试验需要分别解释。
- 只允许对明确命名、指定长度范围的独立毫米参数提出自动赋值。缺权限、非长度、同名约束未合并、无可行交集或未明确的相关硬条件均不能自动采用。允许范围不等于已证明的结构安全域。edits.manufacturing 也可包含连接尺寸任务，只有完整的 old、proposed、allowed 和 name 才是自动候选。用 intent.propose_dimensions 得到独立副本，再由可信宿主调用 intent.build 和原设计工具重建并复查。不得执行工单中的任意脚本。
- required 的 check 指定报告里的 code，feature 对应该检查的 issue_id。condition 用于特定载荷检查，不能借用另一工况。required 只检查是否测过，结论看原项。sections 的点按零件局部坐标定义，需要位于材料内部，两端沿法线穿出。tool_diameter_mm 是已确认的拆撑工具有效直径。多处声明取较大值。另见[局部检查](localcheck.md)和[切片核对](deposition.md)。

## 0.9 在建模前处理缺少的判据

把影响分件、摆放、装入或功能的局部特征写入零件的 `manufacturing`。以下片段模拟 35 mm 的候选桥跨。数值来自示例设计，没有假设打印机能跨过这段距离。

~~~json
{
  "manufacturing": [{
    "id": "roof", "metric": "bridge_mm", "value": 35, "unit": "mm",
    "axis_deg": 90, "parameters": {"anchor_a_mm": 2.5, "anchor_b_mm": 3.5},
    "parameter": {"name": "span", "limits_mm": [5,40]}
  }]
}
~~~

1. `plan`、`intent.preflight` 和 `check` 先匹配设备、材料、方向、特征和工况。缺少数值时看 `rule.missing_value`。缺少适用限值时看 `rule.missing_limit`，按 `target` 和 `issue_id` 找到零件和特征。先向设计端确认功能要求，必要时调整分件、方向或支承位置。
2. 目录中来源为 `test` 的指标、原位打印间隙和有可调参数的特征默认要求适用判据。其他特征可标 `critical: true`。普通未设限指标仍在 `rules.decisions` 中记录覆盖状态。局部几何建议只按原严重度报告。定向试片、机器能力和产品尺寸要求分别保留。
3. [专项试验](process_tests.md)可为缺限的桥跨、水平通孔、斜面悬垂，以及低于项目筛查值的直立薄壁生成候选。上例在 `process_tests.requests` 中对应 35 mm 跨度。试验验收条件如最大下垂量由功能要求决定。没有对应试片族的指标只提补证任务。
4. `parameter` 是 CAD 可改尺寸，`parameters` 是试片几何。后者仅接受[相应试片族](../assets/process_tests.json)的参数，缺项采用待确认的筛查原型值。可选 `axis_deg` 为设备 XY 平面内的试片方位角，范围为 [0, 360)。`direction` 是规则匹配标签，不推算为设备方位。缺方位或验收条件的试片任务不能直接制样。同一特征已有同级、同向、同参数、同工况的有效工单时复用其证据或待测请求。试片通过不能自动生成通用上限。
5. 零件上的 `wall_mm`、`floor_mm` 表示整件最小值。在命名特征中同时声明该极值时标 `whole_part: true`。两处读数一致时只检查一次。矛盾的整件极值、局部尺寸小于整件最小值、同一 ID 有不同声明均触发 `rule.declaration_conflict`。重复的相同声明会合并筛查。自动改值还要求工单中每个 ID 唯一，且不得联动修改未授权的整件极值。

## 如何看报告

先看 report.json 的五问和 feedback。查看 rules.json 的 selection、生效摘要 active_sha256、facts、decisions 和 checks，随后进入 [joining.json](joining.md)、[deposition.json](deposition.md) 与 [process_tests.json](process_tests.md)。校验 report.manufacturing 中各文件的摘要。测量方法、实际测值、阈值和结论各自保留。外部原始测量按定向 CAD 回执追溯。

|覆盖标记|适用范围|
|---|---|
|measured|有实际读数或可观察项目。plan 的声明仅供预检，查看 method|
|no_features、disabled|本次没有对象，或未运行，均无通过结论|
|missing、missing_limit、incomplete|缺测量、缺判据或覆盖不足。低于硬限制的已知反例仍阻断|
|screen_only|与特征工况绑定的试片风险估计。不能替代成品复测|

interfaces 的轴向分段可对应同一外部孔。fit_candidates 是定位线索。孔内实心环槽、非同轴段、多个可能归属与装配配合分开判断。抽测截面、工具直线和路径覆盖都不能证明全体积可制造。

改版坚持同一身份、同一规则和同一或更严格的限值。用 --previous 传入前版报告。changes.outstanding 跨版保留未解决阻断。检查缺失、仅删除声明、改弱阈值或换规则保持 review。若真正删除特征或分拆接口，需原设计端确认谱系和功能去向，重建评审基线。defect_removed 仅适用于该检查，不代表已批准整机或打印。

## 维护一条库规则

新规则沿用上例 requirements 的单个对象，通用库记录不得指定 part。独立正反例 controls.json 为数组，每项包含 id、value、unit、source、满足规则范围的 context 以及 expected，分别为 pass 和 fail。trial 只对同一版目录的已封存 check 报告回放该项。它统计有依据的测量、未知项和会触发的条目，不能代替历史模型重新求解。未命中该指标的模型不计作通过。无实测量、正反例不齐、结果不符、未确认影响或摘要过期均不能启用。

~~~text
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rule-change candidate rule.json --actor designer --reason proposal --out candidate.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rule-change trial candidate.json --actor reviewer --reason regression --controls controls.json --reports previous/report.json --out trial.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rule-change active trial.json --actor owner --reason reviewed --reviewed TRIAL_DIGEST --out active.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rule-change retired active.json --actor owner --reason superseded --out retired.json
~~~

仅当责任人审核受影响结果后加 --accept-changes。TRIAL_DIGEST 使用 trial 返回的 trial_sha256。只把明确批准的记录头按 {"file":"active.json","sha256":"文件摘要"} 放入 rulebook.records。退役时将该引用换为退役记录。一个 ID 只允许一个记录头。原有冻结工单仍能重现历史版本，新工单由宿主选择当前审批头。文件摘要保证内容可比，人员身份、访问控制、分发与撤回由宿主负责。未接入 CNC 加工仿真或生产控制。
