# 设计工单和 CAD 导出回执

适用于新设计和独立改版。可先使用 [作业约定](contract.md) 的 case。Genovate 或需求端给出 brief 和 preserve。原 CAD 工具声明可编辑尺寸、止退、装配动作和运动关系。SimpleCAM 消费这些信息并检查证据，不能推测真实上限或代签设计批准。

## 单一输入

case.design 是可选扩展。新任务显式提供 design 并调用 intent.build。没有该扩展的旧案例继续按原模式检查，不能声称它经过设计前置。例中 P1 为孔件，P2 为销，端点为装配系中长槽两圆心。实际任务应附来源文件引用、完整实例、机型和动作。

```json
{
  "design": {
    "origin": "owner",
    "channels": [{
      "id": "guide", "motion": "stroke", "phase": "operate",
      "fit": "seat", "size_basis": "centred_total",
      "source": "Drawing 17, datum B", "ends_mm": [[-8,0,0],[8,0,0]]
    }],
    "sources": [], "floating_pitch": []
  },
  "fits": [{
    "id": "seat", "kind": "slide", "model": "pair", "parts": ["P1","P2"],
    "values_mm": [5.4,5.0], "min_mm": 0.05, "max_mm": 0.8,
    "parameter": {"part":"P1","index":0,"name":"GuideWidth","limits_mm":[5.3,5.5]},
    "features": [
      {"part":"P1","center":[0,0,0],"axis":"Z","span":"Y","hole":true,"mm":5.4},
      {"part":"P2","center":[0,0,0],"axis":"Z","span":"Y","hole":false,"mm":5}
    ]
  }]
}
```

- 数值只示字段。双边总尺寸偏差在同心对称假设下才可对半分摊。显式面偏差、位置偏差、变形和网格项保留。缺上限或下限写入 open_items。不可通过扩大允许间隙、删减动作或省去公差得到合格结论。
- 省略 ends_mm 表示圆孔。双扁轴用 flats 指向同轴同心、相位固定的第二项对边配合。pin 指定分离的输出端口。blind 为 true 时用整根销的轴向范围加全额预算验证孔底。只支持主轴对齐、无轴向运动、受支持的平面运动链。不得用于螺纹、过盈、胶合等。端口拆分不能丢掉其余材料的普通检查。
- 有双孔约束时，设计者必须在 floating_pitch 明确可浮动的孔距链。没有依据则不填。默认将双孔中心距分摊与偏心独立叠加。完全同源的 sensitivity_only 只作敏感性分析。检查位姿之间的连续区间，分别检查全槽空间、销所在实体及附近肩面。进给路径、回程、防松及扭矩另核。
- sources 每项由 file 与 sha256 组成。库存件须带源摘要和文件。设计工单只固定设计输入，材料与朝向、工艺、位姿和主要约束包含在摘要内。导出回执另绑定几何版本，工单不携带可执行代码。

## 调用

从自己的项目目录运行。将可信安装目录下的 scripts 放入宿主 Python 的导入路径。生成 CAD 的进程由平台注册，禁止从用户 JSON 执行命令。参数化模型、源程序或原生工程应可重建。

```python
from simplecam import intent
from simplecam.common import read
from pathlib import Path

def export(order, job):
    # host_cad 是部署方自己的 SolidCraft 或 CAD 适配器。
    result = host_cad.generate(order, job)
    return {k: {"step": intent.reference(v.step), "native": intent.reference(v.native)}
            for k, v in result.items()}

case = read("request.json")
screen = intent.preflight(case)
# 若需修改已授权的第一尺寸，可先调用 propose_dimensions，再审核工单。
built = intent.build(case, Path("jobs/revision"), export, root=".")
intent.verify(built, Path("jobs/revision"))
```

1. plan 对带 design 的输入写出 design.intent.json。preflight 复核设备、包络、材料、配合和已配置连接。build 要求新目录，调用导出前写入工单及 preflight.json，阻断状态不会调用 CAD。未知项只能进入待验证分支。
2. CAD 端用工单生成定制件及配套的原生文件，返回本次导出的实例。保持未导出的已知件。build 验证 STEP、原生记录、来源与工单，写入 cad.intent.json 并返回 case.json。后者仅标记几何交付，仍须审查。手动接入可用 publish(case, work_order, folder, root, native, mode)，先自行运行 preflight 和核对凭据。导入旧版的 mode 用 reimport。
3. 运行 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" verify-intent jobs/revision/case.json`。然后运行 codesign。指定 --run 复验已变零件并更新装配、工况和分盘。若出现 intent.stale、intent.missing、codesign.intent，停止使用该结果。即使原生回执有效，也必须读取 intent.json 中的 fit.section 和各通道状态。文件摘要防止版本串用，不能证明来源可信。
4. 筛查结果保留在 travel.json。intent.json 的 decisions 仅分析原 budget_exhausted，按动作、实例对、工作阶段匹配。conditional_bound 表示模型条件下防卡余量为正。functional_limits_complete 说明已声明的相关配合上下限完整。两者都不代表整机放行。未覆盖项和样件任务继续保留。
5. propose_dimensions 只生成副本，对同一可编辑第一尺寸求交集。depth_edit 依据设计方给的共同孔深增量、余量、上限和每座同一基准下的深度、销端、后壁及最小保留厚度，返回最小可行网格或无解。原 CAD 端复核局部差体、功能面和真实壁厚。已有 iteration.cycle 可对带 design 的受控参数改版，在回调前写入新工单，回调须额外提供 native 映射。几何、证据或运动范围变化需重验。只有原 CAD 责任方可以采纳。
