# 刚体定位、有限行程与终点净距

在方案选型后、冻结参数前，为每个相对刚体在 case.dfma.locating.groups 写一条局部定位要求。以装配世界坐标表达，长度单位 mm。先用 auto-plan，再由授权宿主调用 [loop.run](routing12.md)。复用已有的工单、CAD 回执、配合、[分状态接触](states12.md)、全行程和[复验](evidence13.md)。没有定位声明的旧案可以用 study 单独试算，沿用原证据等级。

### 1　核对自由度

- id 为稳定接口号，part 为活动件，reference 为定位参考件。origin_mm 是运动参考点。guides 表示所声明的理想双向导向约束，每条有独立 id、point_mm 和单位法向 normal。不能把可能分离的单面接触当成双边约束。螺栓过孔不自动提供同心定位。
- free 是必须保留的自由运动列表，每项为 kind 和单位轴 axis。支持穿过参考点的 rotate 和直线 slide。需要限位的唯一平移另外放进 travel，不在 free 重复。
- 对每条约束以法向和力臂叉乘法向形成六列矩阵，对转动列按公共长度归一化。比较秩和允许子空间。lost_dof 表示设计运动被限制，extra_dof 表示多余运动。二者可同时出现。dependent 列出冗余行，判为待核，需区分有意承载、装配误差及柔性让位。接近奇异同样待核。
- 结论限于名义位形、单个刚体相对参考的微小运动。没有 travel 时检查范围止于声明的导向。多体闭环、有限转角、间隙后的姿态或柔性预载需独立运动分析或工程求解。

### 2　核对实际终点

travel.axis 为单位矢量。positive 和 negative 分别指定正负限位。两者必须齐全，单侧空缺视为缺少止退。每端用活动面点 moving_mm 和固定面点 fixed_mm 定义名义行程，方向须与该端一致。loss_mm 和 gain_mm 为最短与最长行程的**非负累计偏差**。检查最短行程不小于 min_mm、最长不超过可选的 max_mm。max_mm 未声明时只核对最小行程和有无实体止挡。工作行程不能代替止挡行程。

每个 guards 项表示同方向另一对必须避让的面。名义终点净距等于该对初始轴向间距减实际到挡行程。再减去 budget_mm 和 min_mm 得到余量。budget_mm 是两条尺寸链相减后仍然存在的差动误差上界，需说明共同项、同向误差、定位、跳动与受载方向。不要重复扣同一项，也不要假定未量测的基准精度已经实现。

CAD 后从对应实体读取有界平面、法向及几何摘要，用相同在位件集合检查到挡的连续平移。点不在面内、共边歧义、法向不对、实体变更或未覆盖时不能销项。此项只验证给定姿态的止挡、指定避让面和通道。未声明的相邻面、任意转角下的最小距离、止挡的强度、摩擦及寿命均需补证。

### 3　声明样例

以下数值仅演示输入格式。例中导套可转动并有轴向浮动。两截面的各两条径向约束合计秩为四。面点应由结构设计端指定，并在每次实体回读时复核。

```json
{
  "groups": [{
    "id": "bearing",
    "part": "sleeve",
    "reference": "pin",
    "origin_mm": [0,0,0],
    "guides": [
      {"id":"ax","point_mm":[0,0,-1],"normal":[1,0,0]},
      {"id":"ay","point_mm":[0,0,-1],"normal":[0,1,0]},
      {"id":"bx","point_mm":[0,0,1],"normal":[1,0,0]},
      {"id":"by","point_mm":[0,0,1],"normal":[0,1,0]}
    ],
    "free": [{"kind":"rotate","axis":[0,0,1]}],
    "travel": {
      "axis":[0,0,1],
      "negative":{
        "part":"pin","moving_mm":[0,0,-1],"fixed_mm":[0,0,-2],
        "min_mm":0.8,"max_mm":1.2,"loss_mm":0.1,"gain_mm":0.15,
        "guards":[{"id":"wall","part":"pin","moving_mm":[1.5,0,-1],
          "fixed_mm":[1.5,0,-2.1],"min_mm":0.12,"budget_mm":0.14,"parameter":"face"}]
      },
      "positive":{
        "part":"pin","moving_mm":[0,0,1],"fixed_mm":[0,0,2],
        "min_mm":0.8,"max_mm":1.2,"loss_mm":0.1,"gain_mm":0.15
      }
    }
  }],
  "parameters":[{
    "part":"sleeve","name":"face","owner":"solidcraft","value_mm":0,
    "limits_mm":[0,0.7],"increment_mm":0.05,"auto":true,"complete":true
  }]
}
```

### 4　只改允许的尺寸

guards 中有 parameter 时，moving_mm 是偏移为零的活动面基准。正值沿该端运动的反方向退让，等量增加净距。所有同名同件使用点共用一个参数。要求 CAD 端 明确授权 auto、确认使用清单 complete、给出 limits_mm、increment_mm 及可选的最小非零特征 min_nonzero_mm。单位均为 mm。上例至少需增加 0.16，按 0.05 网格选 0.20。可改尺寸仅覆盖这种单调、可由设计端独立改变的局部面偏移。不能替代任意装配位置或止挡布局优化。

若涉及库存、其他配合尺寸、矛盾约束、未授权参数、缺失导向、未匹配测量、无可行网格或多来源修改冲突，禁止直接改动。连同参数和定位声明一起签发，宿主从 order.dfma.locating.parameters 读取新值。loop.run 执行一次重建，核验回执、实际工作面和相邻风险。proof 记录专项结果，closed 仅在所有检查通过且无对照退化时列出。geometry_improved 只允许进入工程复核，physical_release 始终为 false。
