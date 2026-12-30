# 把 CAD 方案交给 SimpleCAM 复核

先运行 `handoff`。如果没有生成 `request.json`，先看 `plan.html` 中的下一步。存在工单时，仅重建其中授权的零件。标准件保留原文件和装配位置。

| 你的输入 | 选用的接口 | 输出 |
|---|---|---|
| 已有 STEP 和原生文件 | `pack-return` | 可交回的 `return.json` |
| 已有 CAD 工程，缺少 STEP | `export_step` | STEP 及 SHA-256 |
| CAD 端能生成可信的单文件源码 | `build_owned` | 可编辑源快照、原生工程和 STEP |

只安装你选择的 CAD。将它的命令放在受信的绝对 PATH 目录中。安装 SimpleCAM 不会安装或启动这些应用。

| 接口名 | 本机验证过的命令 | 可构建的单文件 | 可直接导出的产品 |
|---|---|---|---|
| `simplecad` | `sca` 2.3.0.post1 | SimpleCADAPI 的 marimo 笔记本 `.py` | `.scadpkg` |
| `solidcraft` | `solidcraft-cli` 0.74.0 | SolidCraft 命令或配方 `.json` | `.sc` 工程包 |
| `text-to-cad` | `cad` 0.11.30 | 生成单个文档的 build123d `@model` 脚本 | 本机已建文档的 UUID |

text-to-cad 需要当前账户能访问其后台服务和缓存。用 `cad server status` 确认。首次运行可能要联网准备 CAD 内核。沙箱也可能阻止访问已有服务。不要把带有访问令牌的预览链接写入工单。

## 在 CAD 端使用 Python 接口

让调用方能导入本技能的 `scripts/simplecam` 包，例如将可信安装目录的 `scripts` 加入该进程的模块搜索路径。每次用新的输出目录。

只缺 STEP 时，从已保存的工程导出。多文件模型也可先在 CAD 端完成构建，再走这条路径。交回 SimpleCAD 时仍要附可编辑的笔记本。

```python
from simplecam.cad_providers import export_step

step = export_step("solidcraft", "rev02/export", product="cad/plate.sc")
print(step["file"], step["sha256"])
```

**只有本地 CAD 所有者可以调用 `build_owned` 执行已检查的源码。** 这等同于运行本机程序，包含其依赖和文件操作权限。必须信任程序、输入文件及输出目录。禁止把工单、网页或建议中提供的路径直接传给它。散列用于识别文件变化，不能证明代码可信。

以下示例假设工单仅要求 `plate`，CAD 端已核对参数范围，并用自己的生成器写出独立的 `plate.py`。切换 CAD 时，同时换成相应的源文件。

```python
from pathlib import Path
from simplecam import exchange
from simplecam.cad_providers import build_owned

request = Path("handoff/request.json")
refs = build_owned("simplecad", "rev02/build", source=Path("cad/plate.py"))
result = exchange.pack(request, [
    ("plate", refs["step"]["file"], refs["native"]["file"]),
], "rev02/return")
print(result["returned"])
```

构建时先复制源码到新目录，名称为 `model.py` 或 `recipe.json`。源文件应自足，不依赖相邻文件、旧目录或脚本原名。SimpleCAD 另存 `package`，SolidCraft 另存 `recipe`。每个返回项包含 `file` 和 `sha256`。多件工单逐件构建，最后一次性打包。

把 `return.json` 交给 `receive` 重新检查。每个零件须对应一个独立实体，保留毫米尺寸和装配变换。导出成功只说明生成了交换文件。几何、装配、切片和实物试装各自需要证据。若复核要求回改，CAD 端核准参数后在下一版重新生成源码并重复以上步骤。

## 内置联调样件

```text
Mode: unattended
标准销 Ø5 × 16 mm，Z 从 −4 到 12 mm
套筒外径 Ø14 mm，高 8 mm，Z 从 0 到 8 mm
同轴装配，只允许调整套筒孔径
```

示例使用 `assets/cad` 的模板生成源码，再走同一个 `build_owned`。额外回读 STEP，核对实体数量、圆柱轴线、直径、高度与体积。样件的数值不作为其他机器或材料的配合规则。

在源码包根目录执行 `python -B tests/test_cad_providers.py -v` 可离线检查接口边界。需要真实建模时，先把环境变量 `SIMPLECAM_LIVE_CAD` 设为对应接口名，或用 `all` 验证全部三项。真实测试需要完整几何环境，并会调用已安装的 CAD。
