# 第一次检查孔和销的配合

[返回首页](../README.md) · [English](guide.en.md) · [安装帮助](../skills/simplecam/references/setup.md)

一根直径 5 mm 的现成定位销，配一个 3D 打印的可换导套。你能改的只有导套孔径。打开解压目录下的 **`examples/report.html`**，以下两步可以离线体验。

## 1　找出为什么会卡

点 **版本对照**。看右侧的“预计间隙”。原设计的最小间隙是 **−0.25 mm**。负值意味着即使图上能对齐，实物也可能装不进去。

![对照页中，孔径从 5 改为 5.375 mm，预计间隙的下限从负值变为正值。](images/compare-zh.png)

这次要求间隙保持在 **0.05 至 0.60 mm**。把孔、销及位置偏差都算进去，可选孔径为 5.30 至 5.45 mm。示例取中点 5.375 mm，预计间隙变为 **0.125 至 0.525 mm**。这个尺寸只适用于[本例的假设](../skills/simplecam/assets/examples/bushing.json)。

为什么下面还显示“待核”？上方通过的是**间隙计算**。这台打印机还没有同条件的首件测量记录。

## 2　看导套从哪里装入

点 **装配预演 → 下一步**。把滑块拖到“起点”，再缓慢拖回“就位”。拖动左边的模型可以从侧面观察。

![装配预演第 2 步，蓝色导套位于灰色定位销上方，滑块控制沿轴向装入。](images/assembly-zh.png)

预演只显示声明的平移路径。回到 **检查结果**，看“能固定住吗”和“装好后能工作吗”。本例仍需确认止退方式、工作载荷和实物配合。不要把“0 项阻断”当成可以直接投产。

## 3　换成你的打印条件

双击 **`examples/setup.html`**。先选设备，再对照切片器确认材料、喷嘴、打印板与层高。没有对应机型时可以填自定义尺寸。

![打印设置。左侧显示扣除留边后的可用空间，右侧填写设备和工艺，再导出 JSON。](images/setup-zh.png)

点 **导出配置 JSON**。把下载的 `simplecam-profile.json` 移到自己的项目目录。第一次使用可保留“未标定”，结果用于试算。调整配置不会改变上面的示例报告。

[安装完成](../skills/simplecam/references/setup.md)后，可以直接使用[首页提示词](../README.md)。想用命令行时，在**项目目录**放一个单实体 `part.step`，执行下面一行。以下命令按默认安装位置编写，macOS 或 Linux 使用 `python3.11`。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" inspect part.step --profile simplecam-profile.json --out check-01
```

打开 `check-01/report.html`，核对打印方向与外形尺寸。单件按文件姿态检查，整套装配还需提供零件关系和装入方向。下次改用 `check-02`，保留第一次的结果。

## CAD

想亲自重跑导套案例？先选择一个已经安装的 CAD 工具。**只需一个**。这一步会启动对应程序，首次启动可能需要下载该程序的依赖。

| 已有工具 | 命令里的名称 | 需要在本机可用 |
|---|---|---|
| SimpleCADAPI | `simplecad` | `sca` |
| SolidCraft | `solidcraft` | `solidcraft-cli` |
| text-to-cad | `text-to-cad` | `cad` 和本地服务 |

在自己的项目目录执行。使用其他工具时只换 `simplecad`。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" demo simplecad --out demo-01
```

默认使用示例工艺。想用刚才的配置，在命令末尾加 `--profile simplecam-profile.json`。每次使用新的输出目录。

- **先看建议**　`demo-01/handoff/plan.html` 会解释方案。没有满足条件的尺寸时，流程会停在这里。
- **再看复核**　完成回改后打开 `demo-01/report.html`。修改前的报告在 `control/report.html`，CAD 回件在 `transfer/`，复核记录在 `verified/`，这些路径均相对 `demo-01`。
- **用自己的工程**　先和 CAD 端约定能改哪些参数。只有工单明确授权后才重建。详见[文件交接](../skills/simplecam/references/exchange.md)。

示例可自行体验。项目工单、原生文件和日志可能含本机路径与设计资料，分享前请逐项核对。
