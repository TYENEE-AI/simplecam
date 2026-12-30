# 运动接触与功能面

在已建立运动学与行程检查的 case 中启用 `closure.contacts`。空对象会复核有疑问的零件对。若某个止挡或导向面需要单独核对，可显式指定该对，连同 `bounded` 和 `rigid_interface` 一起抽查。

```json
{
  "closure": {
    "contacts": {
      "reserve_mm": 0.02,
      "rules": [{
        "id": "end_stop",
        "motion": "feed",
        "phase": "operate",
        "parts": ["guard", "blade"],
        "kind": "stop",
        "faces": [
          {"point_mm": [4.12, 0.5, 0.5], "normal": [-1, 0, 0]},
          {"point_mm": [1, 0.5, 0.5], "normal": [1, 0, 0]}
        ],
        "min_mm": 0,
        "max_mm": 1
      }]
    }
  }
}
```

- `parts` 使用本次行程中的实例名，输出端按 `主体::端口` 单独声明。`faces` 按相同顺序填写初始总装坐标系内的面上点与单位外法向。优先选修剪面内部的点，避开棱、孔缘和顶点。
- `kind` 可用 `locate`、`slide`、`rotate`、`clamp`、`avoid`、`seat`、`stop` 或 `contact`。这里只检查运行阶段 `operate`，装入路径与止退证据单独检查。
- 上下限约束此处单侧实体间隙。将该姿态的 STEP 最短距离减、加行程误差预算后，整个区间都必须在限值内。示例中若 blade 向 X 正向移动 3 mm，实体距离为 0.12 mm，预算 0.20 mm，紧侧达到 −0.08 mm，应阻断。
- `reserve_mm` 默认 0，额外余量只用于局部改动估算。阈值需要基于实际工艺、载荷和功能确认。

## 阅读 contacts.json

1. 用 `motion`、`phase`、`parts` 辨识问题。先核对 `classification` 及 `residual_mm`，后者取自行程采样，已经计入误差和最低净间隙。名义穿透、采样预算不足、区间未覆盖分别处置。
2. `witness` 记录在 `at_q` 处从实体计算的一组最近点 `a_mm`、`b_mm`，单位 mm，坐标系为总装。实体距离 `gap_mm` 与行程网格距离 `mesh_gap_mm` 可以不同。出现穿透时优先定位穿透姿态，复核 `common_mm3`，不推断分离法向。若 `solutions` 大于 1，其他最短区域仍需复验。
3. `mapping=face` 表示双侧实际面与一条具名配合的特征、方向匹配。`explicit_face` 来自显式规则。面上点到修剪面容差为 0.00001 mm，方向点积须超过 0.9999，面序号只对本次几何及分割有效。单凭 `fit_ids`、`group_ids`、`link_ids` 不能认定局部接触意图。
4. 穿透或明确局部超限会阻断。标称螺纹、面对应不明、行程缺失等保留待核。单个合法接触点不豁免整对或其他姿态，原行程结论保留。
5. `proposal.minimum_gain_mm` 给出恢复零余量所需的局部增隙下界，最终余量必须严格为正。仅当中心固定、对称变化且紧松两侧均有约束时，才可用两倍的单侧增隙估算孔径或槽宽总变化。若触及松侧上限，结论只适用于这类调整。缺失限值或需要夹紧保持时先补证。变形主导时请 SimpleCAE 复核同一姿态下两面的法向相对位移。所有建议均为 `auto_apply=false`，改动需经授权后由 CAD 重建并重算全程、相邻件与保持条件。

## 离线复核

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" locate case.json --review review --html review/witness.html
```

打开 HTML 后选零件对，拖动旋转，点击“局部”放大见证点，“剖开”隐藏见证点前方的表面。页面内嵌两件的显示网格和计算结果，浏览器需支持 WebGL。黄色标记始终叠加显示。页面只展示该驱动姿态，不替代整个行程检查或实物试配。
