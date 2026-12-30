# 构型阶段的制造与装配设计

[功能区样例](../assets/concept.json) · [动作与复核表](../assets/dfam.json) · [工单](intent.md) · [前置检查](preflight.md)

以独立功能单元和接口建图。先锁定不可改的标准接口、玩法、运动与维修、操作方向和设备条件。没有真实结构时，用同一总装坐标系下的空间单元表达功能。宿主从需求中提取关系，标明推断与限制，缺少关键作用面时先追问。图内的单元是功能区，允许后续合并。不要先把历史 STEP 的分件答案塞入输入。

## 最小示例

在自己的项目目录用新的输出位置运行。样例的导向区要可拆，两个加工特征要求的轴向不同，批头又大于给定空间。查看为什么排除了合并与螺钉、保留独立接头和两个独立摆向。

```powershell
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" patterns
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" concept "$HOME/.agents/skills/simplecam/assets/concept.json" --out jobs/search
'{"foot":"Base","guide":"Sleeve"}' | Set-Content -Encoding utf8 jobs/bindings.json
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" decide "$HOME/.agents/skills/simplecam/assets/concept.json" --bindings jobs/bindings.json --out jobs/choice
```

- `concept.json` 记录方案、被排除的连接、构型失败原因、非支配集合和推荐项。每个接头的允许方法构成分支。沿一体化边求连通分量，再按整个分量同时检查成形方向和装配可达。保留同一候选下的分件、朝向、连接和进件顺序。
- `decide.json` 保存功能定义、完整候选、映射与选择依据。映射的键覆盖全部功能，同一组必须映射到同一实体，不同组不得借同一实体复用。默认按首选项。用 `--option 候选ID --reason 选择理由` 选取其他非支配方案。
- `handoff.json` 是交给各端的几何和责任清单。Genovate 读允许包络、保留区和接缝。CAD 端 读分件、参数范围、定位与止退、打印摆向和动作。SimpleCAE 读载荷工况、受力接头、层向。SimpleCAM 给出复核与缺证任务。文件不携带可执行脚本或打印授权。

## 输入约定

长度为 mm。所有空间点都在右手总装坐标系，box_mm 和 reserves[].box_mm 为两角点。+X、-X、+Y、-Y、+Z、-Z 都指带符号的总装轴。

|字段|含义|
|---|---|
|project、intent、machine、preserve|产品标识、功能目标、设备工艺和保持项，沿用 case。必须给 FDM 成型空间、喷嘴和层高，或可由设备资料明确取得。|
|functions|每个功能区有 id、role、box_mm。定制件声明 material。库存件用 stock_sha256 锁定实际 STEP 身份，不能安排打印。装配代理仅在整个长方体真为实心时声明 solid 为 true。|
|base、before|首件功能区，以及可选的先后关系，如 [["A","B"]]。强制先后也会排除两者合体。|
|entry、up|功能区可分别给定允许的接近侧与打印 Z 方向数组。+Z 装入表示从上方沿负 Z 到位。up 的单个值代表总装中哪个方向朝打印机上方。|
|features|每区可选的局部数组，各自给 id、kind、axis，axis 是 X、Y、Z。bore 的 vertical 硬约束轴向。load 的 max_abs_z 限制与层法线方向余弦绝对值。roof 用 down 给出外法向，同向朝下时检查支撑。|
|access、clearance_mm|局部支撑能否取出及清理包络。不可接近时拒绝需支撑的方向。可清理仍须回读切片。仅 roof 在 relief=true、functional=false、loaded=false 时可提出非工作区斜面改型。|
|interfaces|每条边有 id、pair、moving、service，后两项为是否相对运动、是否需分离维修。可选 loaded、entry、continuous、seam。只有同材、刚性、不需拆修、空间接邻且允许连续成形才会合并。seam=false 禁止在此分件。|
|methods、require、facts|允许动作可取 integral、connector、snap、screw、bayonet、adhesive。默认前四类。require 限定必须方法。facts 按方法填写 [接头目录](../assets/joining.json) requires 布尔值。false 排除，未填保留待核。仅在明确 mechanical_only=false 且写出 exception 等条件下考虑例外胶接，仍需人工批准。|
|tool_mm、driver_mm、access_mm|接头操作包络、批头直径、通道直径。零余隙不接受。安装最后一端时检查其他已装件是否妨碍操作。|
|reserves|保留区给 id、purpose、box_mm 和允许占据的功能编号 allow。适用于扫掠、抓握、维修、造型保留。实心占用阻断，代理重叠待核，实体阶段按 STEP 重新求交。|
|variables、loads|可调配合参数声明 function、name、limits_mm。实体工单须存在对应参数。loads 原样交给工程端，承载和挠度需独立复核。|

## 如何比较

先排除硬冲突，再从同基线候选保留非支配解。默认按待核对象数、支撑风险位置数、工具种类、打印件数、接缝数、需修改外形的位置数、各件高度总和与包络占地总和逐项择优。priority 可用 `uncertain, support_sites, tools, pieces, joints, edits, height_mm, footprint_mm2` 的子序列调整优先次序。待核对象按任务前缀归并。高度、占地和风险位置都是代理量，不能当作实际工时、用料或支撑体积。射出动作或接头载荷未证时，不得把排序代替强度计算。新事实仍须通过实体与装配检查。

每组试六个轴向和两种横向包络，保留首个能放下的横向。以装配前缀缓存搜索轴向直线进入的顺序，优先较少未核的路径。反序为拆卸复核的起点，卡合释放、双手和工具操作仍待证。最多 32 个功能区、64 条接口，单分支最多 1024 个装配前缀。budget 默认 512，上限 4096，分别限制方法组合和候选数。方向在方法组合间轮流取样。bounded 表示未搜完，enumerated 只限本离散模型。非轴向动作、自由曲面自动拆分和拓扑优化不在范围内。无解应回设计端改变允许边界，不能扩大功能公差。

## 绑定与反馈

1. 把 decide.json 全文放入 case.dfam，保持 project、intent、machine 和 preserve，case.design 采用 owner。case.brief 用 handoff.json 的 brief，可另加说明。采用绑定的实例 ID、接头 ID 和方法，connector 可对应 seat，screw 可对应 thread。moves 是起始建议，正式工单需补充几何、保持、工具、动作和工作行程。局部到打印矩阵等于候选 rotation 乘局部到世界旋转。额外库存紧固件须单独列出。
2. 运行 plan，按 [前置检查](preflight.md) 将同版报告交给 intent.build。原设计工具生成 STEP 与可编辑记录。check 或 codesign 回放选中方案，查分件、方向、接头、动作、实体包络和保留区。候选中的 pending 记录概念阶段尚待核的事项，不替代最终 CAD、切片与实物证据。历史无 dfam 案例保留原复核能力。
3. 调用 `python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" rethink job/case.json --review job/review --out jobs/response`。校验报告与案例摘要。先补证或恢复失效输入，有可行参数则给原设计端重建。硬阻断无数值解时按问题涉及的对象排除等价失败分支，返回新的构型或要求上游修订。应以相同设计输入、更新的实例映射和 `decide ... --branch jobs/response/rethink.json` 选择新分支，保留父记录和复核任务。不得把旧 CAD、受载、运动或切片证据当作新版本结果。更改需求或设备要开新搜索并在宿主记录关联。
4. 原版与新版使用不同输出目录。新 CAD 必须重走正式工单。用 --previous 继承风险，受影响几何和相邻件按原判据复核。SHA-256 用于绑定和意外篡改检测，身份、审批和可信输入由宿主控制。
