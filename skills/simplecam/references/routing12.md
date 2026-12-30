# 从一份工单做一次受控改版

## 决策接口

在首次 CAD 前调用 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" auto-plan input.json --out plan` 或 `loop.plan(case,root)`。检查 `action` 与 `candidate`。输入为原始工单，含设备、功能要求、所有尺寸使用点、原生参数权限、工况和标准件哈希。引擎重算预检，外部文件里的建议无执行权。

|结果|设计端动作|
|---|---|
|build|按当前声明建模，缺证项仍在 obligations.requests。|
|rebuild|出现已授权、落在共同窗口内的修改。普通配合读取 preflight.edits，传动或同批预测读取 job.assignments。CAD 端 只接收本次 candidate。|
|bind_parameters / verify_interface|核对所有使用点、参数权限、接口和实测来源。禁止偷偷调大允许值。|
|resolve_dependencies / review_conflict|分离多个提案源，查明相互影响。每次只允许一个来源，重新预检后才能继续。|
|revise_interface|同一目标已无合适尺寸或工作段。检查 reason.conflicts，再把结构候选交还 Genovate、CAD 端。已有工程复核时可用 rethink。|

宿主 Python 用 `loop.run(case,output,exporter,root,collect=collect)`。exporter 接收封存工单与新目录，按 [原生回执](intent.md) 返回结果。collect 只能追加同版工程、定向和制造证据。改版对比传入原工单 baseline 与已验签 previous。调用后看 loop.json、case.json 和 review/report.json，保留 input.json 与 decision.json。一次最多一次实体重建。未通过复验的结果不能自动采用。用 `loop.verified(output)` 对已重建的任务核查输入、证据和判定。旧 adapt 接口继续可用。

## 传动与装配

沿用 [双扁输入](transmissions11.md)。先用 [共同可行域](domain12.md) 筛选，再把选定用途和真实端口接入 case.dfma.transmissions。除角度，还可给 max_rim_travel_mm 和 output_radius_mm，按弧长换算，两种目标取较严者。该值仅适用于相应输出点。传动允许角度不代表末端定位误差。

- 标准轴身份来自与 STEP 匹配的 interface.json。轴向直段为伸出量减去轴肩。功能区或 envelope_mm 为世界坐标系下的 [[xmin,ymin,zmin],[xmax,ymax,zmax]]。向实际轴向投影后求正负 end_float_mm 两端最大可能重合的较小者。与概念约束同时存在时不得扩张已签发的包络。仅是估算的附加包络可标 envelope_mode 为 estimate。未知保留待核。可行上界不能证明整段都是工作面。
- 只允许有真实驱动参数、授权范围和增量的开口自动收窄。上界、传动精度、径向预算和用途必须同时满足。无解时查看 axial、allowed_flat_mm、best_limit 和 constraint。完成后核对 STEP、两侧工作面、[分状态路径](states12.md)及[工具和实际支撑](process12.md)。
- torque_Nmm 派发 load/torque/<id>。名义单点力仅供估算。单个线静力载荷不能验证传动接触。不同载荷路径、受力面与工况应重新分析。
- obligations.concept_pending 将原承诺关联到当前 tasks。没有等价检验时建立 commitment/... 待办并保留责任方。不能用普通碰撞检查消除局部受载、螺纹匹配或工具条件。
- 同条件对照查看 closure.paired，保留新覆盖、消失的证据、基准改变、状态变化和具体数值。旧 changes 只作兼容。相同行程、采样与间隙预算下追踪各配对未截断的最差余量，另列局部受载余量和换向角。若某个检查改了名字，只有同一项旧缺陷复验消除才算改进。即使等级相同，余量下降也要暂停采用。未覆盖的刚性接触、缺失的旧报告附件或未复核工况都不能当作改善。
