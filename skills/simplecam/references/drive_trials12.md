# 双扁实测与独立盘次

以成形后的全尺寸首件验证指定接口。普通孔销仍使用 [同批孔销](learning11.md)。两条通路不互换补偿。不同喷嘴、层高、打印方向、材料批次、调湿、几何、修订、设备或实物轴变更后需重新测量。

1. 在对应版本的已导出工单中，机器声明 model、device_id、plate、nozzle_mm、layer_mm、preset_sha256。轮毂声明 material、lot、conditioning、rotation。两件都有 file 和 sha256。标准件另有实物 instance_id。输入 drive-scope 前标明真实身份，勿以示例代填。
2. 运行 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" drive-scope case.json --drive joint --out scope`。使用返回的 scope_sha256，保留该工单。双扁轮毂的整件 STEP 就是本次首件几何依据。
3. 一盘至少三件，各自独立编号。冷却后、无修孔或研磨，分开量圆弧直径和两平面间距，各重复装夹至少两次。使用能接触到该几何的量具，注明测量不确定度。固定轴与基准，断电低力双向靠紧，记录两次刚好接触位置之间的总角度。对每件分别记录 smooth、tight、blocked 或 loose。记录重印次数。无法测量不要填零。
4. 使用下列结构保存 JSON。示例只展示一个空样本，不可当作测量导入。coupon 为实际首件 STEP 文件引用。所有 file 相对工单或为绝对路径。将记录自身的 {file,sha256} 放入 case.drive_trials[joint]，用 auto-plan 重新评审。

```json
{
  "schema":"simplecam.flat-trial/1", "origin":"observed", "scope_sha256":"",
  "operator":"", "instrument":"", "run_id":"", "date":"",
  "cooled":true, "as_printed":true, "uncertainty_mm":null, "retries":null,
  "coupon":{"file":"","sha256":""},
  "samples":[{"id":"","bore_mm":[],"opening_mm":[],"outcome":"","backlash_deg":null}]
}
```

分开统计两种几何的偏差中位数、仪器不确定度外扩范围和接触结果。偏差反数是校正参考。用于选型时，各自扩大独立公差预算，无法据少量样本缩小设备保守值。按扩大后的范围重新求可行扁宽，无法顺利装入或实测超标时停止。改版只继承保守预算和来源摘要，实测失效，必须重新取样。原始试测不能直接令整机通过。

5. 用三个独立 run_id 记录原版、改版、同改版留出盘。为每一盘保存带测量引用的独立工单。留出盘禁止回流到选型。把三个工单的文件引用写入 `{"schema":"simplecam.drive-series/1","drive":"joint","original":{},"candidate":{},"holdout":{}}`。运行 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" drive-series series.json --out analysis`。按同设备和实物轴比较最差换向空程及改版的批间偏差。必须逐件记录换向角才能比较。卡住时只提交原始失败记录，不能杜撰角度。只能检查声明与文件一致性，操作人仍需核实取样、独立盘次及量具。
