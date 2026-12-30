# 把零件交给 CAD 修改，再复验

[English](exchange.en.md) · [安装与排障](setup.md) · [单件检查与报告](visual.md)

**只有 STEP？** 先做[单件检查](visual.md)。需要改变尺寸或检查装配时，再让 Agent 准备项目文件。SimpleCAM 给出本次允许改动的范围，CAD 负责修改源文件，SimpleCAM 复核交回的模型。

在**自己的项目文件夹**里打开 PowerShell。下文使用默认安装位置。macOS 和 Linux 在终端里把开头的 `python` 换成 `python3.11`。每次运行使用新的输出名称。

## 先试一次，无需 CAD

下面的命令读取自带的定位销与导套示例，把试算结果写到当前项目。打开 `plan.html`，查看导套孔径为什么需要调整。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" plan "$HOME/.agents/skills/simplecam/assets/examples/bushing.json" --out plan-01
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report plan-01/report.json --html plan.html
```

示例使用假设公差，尚未绑定真实定位销。试算到这里就可以结束。后续步骤需要自己的项目、几何版 SimpleCAM 和可修改源文件的 CAD 工具。

## 1　准备项目与工单

可以把这段话给 Agent，并附上模型、配置和功能要求。

> 请用 $simplecam 在当前项目准备 case.json。先列出标准件、可改件、必须保留的功能和配合范围。请核对标准件的 STEP、SHA-256 和装配位置，指出缺少的信息。确认后生成工单，只修改工单允许的零件。

让 Agent 按[项目格式](contract.md)填写 `case.json`。将配置中的 `machine` 用于项目，`material` 只用于相应的定制件。确认装配变换 `matrix_mm` 和打印方向 `rotation`。还在选方案时，可先用 [concept 与 decide](dfam.md) 比较方案。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" handoff case.json --out job
```

打开 `job/plan.html`。**没有 `job/request.json` 就停在这里**，查看 `job/decision.json` 的 `action`。有工单时，由 CAD 端核对 `outputs` 中的零件清单、`order.parameters` 的尺寸以及装配和功能约束。保留原项目与工单，供复验时校对。

## 2　收齐模型和可编辑源文件

以下示例假设工单的 `provider` 为 `simplecad`，`outputs` 只有 `sleeve`。等 CAD 将 `sleeve.step` 和 `sleeve.py` 放入项目中的 `cad` 文件夹，再打包。

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" pack-return job/request.json --part sleeve cad/sleeve.step cad/sleeve.py --out delivery
```

每件提供一份单实体 STEP 和一份原生文件。多件时重复 `--part`，顺序为零件 ID、STEP 路径、原生文件路径。SimpleCAD 和 text-to-cad 使用 `.py`，SolidCraft 使用 `.sc` 或 `.json`。源文件的其他依赖由 CAD 端另行保存。

## 3　复验并决定下一步

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" receive case.json --request job/request.json --returned delivery/return.json --out review
```

打开 `review/report.html`，先看阻断和待核。Agent 读取 `review/result.json` 的 `next_step`、`loop_status` 和 `closed`。每轮只生成一个候选，退出码 0 仅表示命令执行成功。

| 结果 | 下一步 |
|---|---|
| `verified_fit` | 只确认 `closed` 列出的配合。检查止退、载荷、切片和实测是否仍待完成。 |
| `rejected` 或 `incomplete` | 查看原因，修正设计或补证据后再开新工单。 |
| 其他状态 | 按报告核对实际覆盖范围。`physical_release` 始终为 `false`。 |

如果上一轮已接受的结果保存在 `prior`，可在本轮 `receive` 命令末尾同时加上 `--baseline prior/loop/case.json --previous prior/loop/review/report.json`。保留旧报告和原引用文件。检查项消失时，仍须核实复验证据。

## 接入其他 Agent 时

- 每个版本只指定一个 `design.cad.provider`。自有工具可用 `shop.cad` 等稳定标识。`editable_parts` 限定可改的定制件，实际交付清单由尚未建模的定制件和 `pending_rebuild` 决定。
- [驱动尺寸](loop10.md)的 `auto` 和 `complete` 由 CAD 责任方核实。只有列全同一参数的所有使用点，才启用自动修改。未声明的依赖需要人工审查。
- 按[文件协议](../assets/exchange.schema.json)和 `job/return-template.json` 生成回件。仅用交付目录内的相对路径和 SHA-256。复验会重算工单、核对文件、测量声明的截面并检查装配。摘要只证明文件一致性，请勿执行来历不明的代码。
- 进一步查看 [CAD 工具接口](cad-providers.md)和[分派与退出条件](routing12.md)。

本机工单和运行日志可能包含绝对路径。交接前检查请求内容，只提供对方需要的文件，避免直接发送整个工作目录。
