# 从打印条件到第一份报告

[English](visual.en.md) · [安装与排障](setup.md) · [多件装配与 CAD 回改](exchange.md)

**已有报告？** 双击 `report.html`，直接看第 3 步。所有页面都能在启用 JavaScript 的浏览器中离线打开。

下面的命令适用于默认安装位置。请在**自己的项目文件夹**里打开 PowerShell。macOS 和 Linux 在终端里把开头的 `python` 换成 `python3.11`。每次运行用新的输出名称。

## 1　填写打印条件

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" setup --html machine.html
```

双击 `machine.html`，对照切片器完成三件事。

1. **选设备。** 多喷头机型选本件使用的模式。找不到机型可选“自定义 FDM”，填写当前模式的 XYZ 成型范围。页面显示的可用尺寸已扣除 XY 四周留边。
2. **核对工艺。** 确认耗材、打印板、喷嘴和层高。壁厚、底厚提示仅供初筛，仍须结合实际切片路径、材料和载荷判断。
3. **展开“留边与装配公差”。** 孔和轴填整个直径的允许偏差，偏心填中心位移。目标间隙另行给出。预填值仅供试算。

点击“导出配置 JSON”，将下载的 `simplecam-profile.json` 移到项目文件夹。修改已有配置时，可生成另一张填写页。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" setup --profile simplecam-profile.json --html revised.html
```

## 2　检查一件 STEP

把单实体文件以 `part.step` 的名字放在配置旁边。使用[几何版](setup.md)运行下面的命令。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" inspect part.step --profile simplecam-profile.json --out first-check
```

打开 `first-check/report.html`。检查采用文件原姿态，涵盖外形尺寸、体积和局部几何。若要指定打印方向、检查装配或交给 CAD 修改，请使用[多零件项目](exchange.md)。

## 3　先看最需要处理的一项

| 页面 | 怎么看 |
|---|---|
| 检查结果 | 先处理“阻断”，再为“待核”补证据。数量按检查项统计。点选问题可查看相关零件，蓝色表示选中件，橙圈标示声明的接口中心，实际干涉点可能在别处。 |
| 版本对照 | 对照同一项目的间隙和尺寸变化。画面只显示当前几何。旧问题消失时，核对检查范围是否变化，并找出复验通过的依据。 |
| 装配预演 | 有装配顺序时可逐步查看。有平移路径时可拖动滑块。旋转、卡扣变形、止退和全程碰撞仍需单独验证。 |

拖动模型或用方向键旋转，按加减键缩放。点“单看选中件”排除遮挡，点“复位”恢复视角。

**对照两次检查（可选）**　修改零件后保留同一项目名，重新执行第 2 步，把输出目录换为 `second-check`。随后生成 `compare.html`。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report second-check/review/report.json --case second-check/case.json --previous first-check/review/report.json --html compare.html
```

只查看已有报告数据时可以省去 `--case` 和 `--previous`。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report first-check/review/report.json --html summary.html
```

**分享前**　`--case` 会读取项目引用的本地模型，请只使用可信项目。模型缺失、校验失败、几何依赖缺失或网格过大时，页面可能省略实体。HTML 可包含项目名、问题描述和几何副本，请检查保密范围。页面不会启动打印。

**需要实测公差？** 让 Agent 按[试片与量规流程](gauges.md)核对试片、预设和切片，用 `gauge-form` 生成测量页，试配后用 `calibrate` 校验并入库。仅导出配置不会写入实测库。
