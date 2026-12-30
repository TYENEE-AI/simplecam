# 由实测偏差反推局部 CAD 参数

适用于 FDM 通孔与圆销的定位、滑动或转动间隙。输入、阈值和建议均用 mm，间隙取直径差。标准件不改。过盈、卡扣、螺纹、扁位、盲孔、双销节距耦合和未知异形面须另建模型。保留原工艺限值、名义值和原始读数。输出只供新版本设计，禁止据此授权生产。

## 建立映射

1. 按 [装配试片与制造能力记录](gauges.md) 提交 `metrology`，绑定完整的观测记录、责任人、设备、耗材批次、状态、打印方向、预设和几何位置。记录须取自同一工单和工艺范围。读数须保留轴向、测量方向和不确定度。同盘多件计作一次打印。不要筛掉较差样本。
2. 在 `fits` 声明 `model=pair`，先孔后销，两侧特征的零件、孔销属性和直径必须一致。给出功能上下限 `min_mm` 和 `max_mm`。两个打印件都要有匹配的试片读数。配对标准销使用原尺寸预算，偏差中心假设为零，不把塑料销的误差移植给金属螺栓。
3. 用 `coordination.bind` 绑定全部受同一参数驱动的位置。只允许修改非标准件孔径。每个目标必须在原功能范围内。下例的目标和参数边界仅为演示。

```python
from simplecam import coordination, learning, adapt

drivers = [dict(part="plate", name="D", limits_mm=[6.6, 7.4],
                owner="SolidCraft", complete=True, auto=False,
                uses=[dict(fit=k, feature="Bore"+k, datum="A", surface="through")
                      for k in ("f1", "f2")])]
c = coordination.bind(case, drivers)
c["dfma"]["learning"] = dict(targets=[
    dict(fit="f1", target_mm=0.50), dict(fit="f2", target_mm=0.54)])
result = learning.analyze(c, dict(stage="plan", root=case_directory))
job = adapt.prepare(c, case_directory, source="learning")
```

原案回顾使用 `learning.analyze(original, ctx, settings={"targets": [...]})`，不改工单或证据映射。额外设置只用于影子分析。已有 STEP 的工单不得事后插入参数绑定冒充原始设计授权。

## 算法与边界

- 每条有符号误差为测量值减名义值。以同一适用名义尺寸、方向的全部读数保留原始范围和逐方向明细。偏差中心取总体中位数。区间为所有读数减各自仪器不确定度的最小值和加各自不确定度的最大值。不会因同盘读数多而缩小仪器误差。这是观测包络，无法证明总体分布或未来良率。
- 孔与销的包络分别为 `[a,b]` 和 `[c,d]`。直径间隙偏差包络为 `[a-d,b-c]`，偏心量在紧侧另扣两倍。孔径逆推值等于名义销径加目标间隙，再减去孔偏差与销偏差的中位数之差。偏心只约束最坏间隙，不作为恒定偏差来补偿。
- 每处可行区间和 `fits.interval` 的原保守预算取交集，再跨全部用途与 CAD 允许范围求交。取各处逆推值的中位数，限制在交集内。交集为空返回 blocked。用途缺失、目标缺失、读数不完整或尺寸不适用时不发改动。当前偏差在新孔径附近保持近似不变仅是待验证假设。
- `investigation_mm` 为试算值。只有 `matched_lot` 同批、全部用途具备 `auto=true` 权限、无试片异常与适用实配冲突，且需要变化时才返回 `mode=candidate` 和数值 `new_mm`。同工艺情景、模拟和影子分析均不签发。操作端从原工单重算 `adapt.prepare`，检查其他阻断项。仅 `status=rebuild` 的候选可以提交给 CAD 负责人重建。禁止把试算字段当成生产指令。
- 新版废止原测量映射、试配记录、切片与旧回执。核对 STEP、各孔剖面、装入和退出、运动、局部载荷与切片，重打试片和首件。保持模型的功能限值和机器公差不变。修改后的名义尺寸没有新测量时，仍然缺证。

## 实际零件试配

实配记录指已制零件，和量规的阶梯孔手感分开。先固定当前实物对应的两份 STEP、成员与材料、工艺、批次、打印方向、参数、配合限值和装配方案。有切片和尺寸映射时也先填妥。调用 `learning.trial_scope(case, "f1")` 保存返回的 `scope` 供操作者核对，再将对应摘要填入实配表。对每一实际样品分别记录，示例中的标识和结论必须替换。

```json
{
  "schema": "simplecam.fit-trial/1",
  "origin": "observed",
  "fit": "f1",
  "scope_sha256": "<trial_scope 返回的摘要>",
  "run_id": "<真实打印盘编号>",
  "specimen": "<试件对编号>",
  "operator": "<测量人>",
  "observed_at": "<实际时间>",
  "outcome": "smooth"
}
```

将外部记录的 `{file,sha256}` 添加至顶层 `case.learning_trials` 数组。记录不写入设计工单。每个 fit、run_id、specimen 组合须唯一。实物几何有测量映射时，加入记录后要由责任人重新核对并更新 `metrology.targets[].case_sha256`，计算范围是排除顶层 metrology 后的当前 case，签核不得跳过。实配范围不包含该签核摘要，以免循环引用。哈希能检查内容一致性，不能鉴定操作者身份或证明样件真实。

结果只接受 smooth、tight、loose、blocked。阻塞触发阻断，偏紧或偏松要求复核。即使顺滑也不证明保持力、寿命或负载能力。不能由手感猜测毫米数。缺少尺寸证据时保留试配事实，不产生数值补偿。版本、材料状态、位置、方向、预设、参数或 STEP 变化应重新试配。
