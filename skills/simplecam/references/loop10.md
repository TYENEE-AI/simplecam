# 从设计接口到复测

1. 用 [构型工单](dfam.md) 确认不变量和离散分件。给允许的接头填[成对参数和作业数量](synthesis10.md)，受力方案填 loads。采用方案的 handoff.CAD.synthesis 是建议，指定 fit_ids 才建立采用尺寸的绑定。Genovate 负责外观、分界和操作体验。只对宿主已经选中的结构做数值回改。
2. 将选择绑定到 case.dfam，新增 case.dfma 对象，启用[补证任务](obligations10.md)。CAD 端 持有源几何与参数，交出某参数的所有使用点、允许域及可否自动重建。标准件不能被选为驱动端。SimpleCAE 负责载荷、支承与判据。SimpleCAM 检查声明及回执、求解允许域，核对[局部几何及逐层路径](regions10.md)。
3. 先执行 auto-plan，遇到未知量按责任端补证。plan 及 build 使用相同硬约束。使用宿主回调时只在独立目录生成一个候选，源设计不变。无可靠选项即停止。每轮回改都要重新走实体、载荷、路径、切片或实物证据，不能沿用被改变的模型哈希。

## CAD 方清单

下例是 drivers.json 的结构。对应的 case.fits 应有两端的 features，依次为内外尺寸，字段包括 part、center、axis、span、hole、mm，且与 values_mm 一致。坐标均为装配系毫米。复用同一个 CAD 标量的其他位置要在 uses 逐一列出。即使首处通过，仍要将其他位置计入。complete 是设计方对使用点完整性的声明，工具无法发现未向它披露的 CAD 依赖。

```json
[{
  "owner":"solidcraft", "part":"Sleeve", "name":"Bore", "limits_mm":[5,6],
  "complete":true, "auto":true,
  "uses":[{"fit":"seat","feature":"cut1","datum":"axisA","surface":"inner"}]
}]
```

```powershell
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" bind-features part.json --drivers drivers.json --out mapped
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" auto-plan mapped/bind-features.json --out review-plan
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" case-index trial-a trial-b --exclude-project heldout --out index
```

回改适用于同值共用的成对尺寸。CAD 端完成特征列表的绑定后，系统将各处最坏条件允许域与参数域求交。可行且获授权时取交集中心。功能上限/下限、原件和工作面均不授权更改。专用轮廓、压配、齿形、花键及缺阈值等不能用普通套孔公式放行。多个制造特征和尺寸共用同一参数时，先返回设计端重新求联合约束。缺参数会收到 bind_parameters，空域为 revise_interface。已有量规目标的自动改版须先重新确认适用范围。无可行关联动作时 rethink 不换无关构型。构型重选需要宿主批准并实际重建。

## 宿主入口

```python
from simplecam import coordination, loop
order = coordination.bind(case, drivers)
verdict = loop.run(order, "trial-a", exporter, root=source_dir, collect=collect)
```

exporter(order, folder) 从批准工单的 parameters 取值，返回 [原生文件和 STEP 引用](intent.md)。collect(case, folder) 返回带新证据的 case，例如制造检测、分析和切片记录，不能变更批准的工单。回调由宿主提供，输入文件不可执行脚本。既有检查基准用 previous 指向原 report.json 并用 baseline 指向其 case.json，回归记录新增风险。没有基准时只能对比前置输入和成品证据，不能声称整机无退化。

|输出|含义|
|---|---|
|decision.json|原问题、授权、可解区间、候选。stopped 时不调用 CAD|
|cad/|重新建模的工作单、前置报告、实体和源文件回执|
|review/report.json|五问及分阶段核验，obligations.json 按任务提供可用证据和缺口|
|loop.json|调用次数、耗时、问题范围、实际截面复查和新增风险。verified_fit 只说明被调整的尺寸闭环|
|case-index.json|由本机核验的历史样本及失败原因，不输出可直接套用的尺寸|

检索可指定 --scope 过滤同一设备工艺、材料、成形方向、接口类型和模型，--exclude-project 留出当前项目。索引从原工单、参数、版本及检查记录重新构造，记录成功与失败。历史经验只可帮助选择检查顺序。哈希用于检错，需要可信的本机档案来源。

可选 --observations 指向“运行目录字符串 → 试配记录”的 JSON 对象。记录须含 report_sha256，operator，sample_id，lot，first_install 和 removable 两个布尔量，正整数 prints，steps（所有实例 ID 到 STEP 哈希），以及 evidence（包含 file 和 sha256 的实测原始附件引用）。缺测留空，不能把 CAD 间隙换算成装配成功率。试配档案不触发自动放行。
