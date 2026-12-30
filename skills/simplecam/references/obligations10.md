# 逐项核实制造和装配证据

在设计工单中显式加入 `"dfma": {}`。保存 plan 结果，导出前由 intent.build 重算，导出后再跑 codesign。核对 obligations.json 的 tasks、requests 和 concept_pending。稳定的任务 id 用来比较版本，scope_sha256 绑定本轮输入和阶段。只使用本轮重新算出的结果。requests 包含警告和硬阻断，physical_release 永远为 false。单项通过只说明该项声明已由相应证据覆盖。

旧工单中已有 dfam 而没有 dfma 时，仍检查显式载荷和同名螺纹接头的工具尺寸矛盾，不更写旧工单内容。给已封存的模型补加 dfma 会改变设计摘要，须回到设计端重新签发。离线评审旧版时，可将原阶段结果作为输入独立派生缺证单，并明确其来源，不得沿用原回执声称经过新版前置设计。

## 载荷

下例是一条写进概念 loads 的设计要求。target 使用功能区 ID。N 为正值，direction 为总装坐标中的有符号轴或单位向量，point_mm 可指定总装作用点。interface 可指定该功能所属的受力接口。多工况使用不同 id。

```json
{"id":"side","target":"guide","interface":"joint","N":2,"direction":"+X","limit_mm":0.25,"region":"interface.pad","metric":"max_displacement_mm"}
```

由 obligations.load_requests(case) 或新工单的 load_requests 获取绑定的实例和 requirement_sha256。在 codesign.coupling.checks 中用相同 id 和 part 定义检查，把该摘要写入 condition.requirement_sha256。按 [受载耦合](coupling.md) 准备选面、材料、网格、支承和实际局部坐标下的单个载荷。校核时转换到总装方向，核对力、作用点、区域、位移上限及回执。已知矛盾阻断，缺任务或回执保持待核。当前只接受已有桥接器支持的最大位移判据。局部探针、强度、多载荷组合或几何经过独立分面时仍需单独验证，不能以摘要或图片代签。

## 工具和退出

按 [连接检查](closure.md) 将连接参数与 paths 交给 closure.connections.specs。若接头类型没有该检查器，或需另加一条路径，可写 dfma.paths。下面展示侧向退出与批头从上方进入。这里假定第 3 步装入螺钉，头顶面 Z 为 6，中心位于总装 XY 原点。用当前几何替换示例尺寸。

```json
{"dfma":{"paths":{
  "slide":[{"kind":"withdraw","part":"Guide","offsets_mm":[[0,0,0],[55,0,0]]}],
  "fix":[{"kind":"driver","step":3,"diameter_mm":4,
          "envelope":{"geometry":"box","aabb_mm":[[-2,-2,6],[2,2,30]]},
          "offsets_mm":[[0,0,70],[0,0,0]]}]
}}}
```

同一工具的概念 driver_mm、access_mm 与 assembly.tools 下的 diameter_mm、access_mm 必须一致。直径筛查不能替代路径检查。工具包络在工作位须达到紧固件头部平面，并能覆盖申报的横向尺寸。轴向批头采用外包盒端面判断，不适用于偏置、斜置工具。可用已绑定的工具 STEP 替代外包盒，按实际路径复查。按安装步骤核对在位件，退出时检查声明的单个拆出件与其余全部在位件。若需先释放夹具或拆除前件，另建相应装配状态。平移路径不证明螺纹旋合、弹性恢复、手指空间和退出力。

## 怎样读缺证单

- 用原始构型的 pending 名称对照 concept_pending。已核实的 sweep 需要实际步骤中移动件和在位件均匹配。工具任务需要对应的工具路径。其他未映射的原声明保留 unknown。
- 成形方向逐件匹配 orientation 的当前姿态，运动接触按运动 ID 与端口配对。名义冲突、预算不足、未确认的局部接触及缺失的工作范围分别保留。
- 标定按配合与定制件逐项记录。满足计量模块全部匹配条件的同批记录可覆盖该项，跨批试算、异常或一般测量仍需核验。不得把覆盖数读成公差合格数。
- 分类检查缺证时只生成任务。使用实际能力补齐工况、工具、配合或姿态证据后，重新检查本轮数据。程序不会自动生成 CAD、启动求解器或启动设备。
