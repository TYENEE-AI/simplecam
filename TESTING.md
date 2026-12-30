# 验证 SimpleCAM 1.4

[首页](README.md) · [English](#english)

日常使用只需按[安装说明](skills/simplecam/references/setup.md)执行 `doctor`。下列步骤供维护者使用。在默认位置安装几何版后，回到含 `tests` 的解压目录，按系统执行下方一条命令。

**Windows · PowerShell**

```powershell
& "$HOME/.agents/skills/simplecam/.venv/Scripts/python.exe" -B -X utf8 -m unittest discover -s tests -v
```

**macOS / Linux**（参考）

```sh
"$HOME/.agents/skills/simplecam/.venv/bin/python" -B -X utf8 -m unittest discover -s tests -v
```

默认不下载依赖、不启动外部 CAD。若环境不允许创建目录链接，相应测试会跳过。需要额外测试时再设置下列变量。

| 环境变量 | 启用的验证 |
|---|---|
| `SIMPLECAM_TEST_WHEELHOUSE` | 指向支持本机平台与 Python 版本的完整 wheel 目录，验证干净安装 |
| `SIMPLECAM_LIVE_CAD` | 选择 `simplecad`、`solidcraft`、`text-to-cad` 或 `all`，运行相应的本机 CAD |
| `SIMPLECAM_CAD_PYTHON` | 指向装有 `cad.build123d` 和 `build123d` 的可信 Python，执行外部定向 DFM 检查 |

### 手动检查

1. 在空项目目录按[图文教程](docs/guide.md)填写条件并回读。默认设备公差应标为未标定。
2. 用 `demo` 检查工单和复验结果。对照初版，确认库存销文件摘要不变、只修改导套孔径，重复提交已签收的工单不会再次发出相同修改。
3. 对照 `result.json` 的 `closed` 和 `paths` 与 `verified/loop/review/report.json` 的 `fit.section`、`fit.budget` 和 `intent.bound`。旧工单、缺失文件或截面不符应阻止确认。
4. 用 `inspect` 单独检查单实体 STEP。没有外部 DFM 时应保留实体尺寸与局部几何检查，外部测量应标为待核。

## English

[Home](README.en.md) · [Installation](skills/simplecam/references/setup.en.md)

For everyday use run `doctor`. To test the source, install the geometry edition at the default location and run the Windows PowerShell or macOS/Linux command above from the extracted folder containing `tests`. Windows x64 was tested. Other platforms need separate verification.

By default the tests use no downloads or external CAD. Directory link tests may skip where links are restricted. For an offline installation test set `SIMPLECAM_TEST_WHEELHOUSE` to a complete directory of compatible wheels. Set `SIMPLECAM_LIVE_CAD` to `simplecad`, `solidcraft`, `text-to-cad` or `all` to run local CAD tools. Set `SIMPLECAM_CAD_PYTHON` to a trusted Python executable with `cad.build123d` and `build123d` for independent orientation checks.

1. Start in a new project and follow the [illustrated guide](docs/guide.en.md). The default profile must remain uncalibrated.
2. In `demo`, check that the stock pin digest stays fixed and only the bore changes. Replaying an accepted job must not request the same edit again.
3. Compare `closed` and `paths` in `result.json` with `fit.section`, `fit.budget` and `intent.bound` in `verified/loop/review/report.json`. Stale jobs, missing files and mismatched sections must prevent acceptance.
4. Run `inspect` on a single STEP solid without external DFM. Dimensions and local checks should remain available. Missing external evidence must remain open.
