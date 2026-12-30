# 安装、检查与排障

[English](setup.en.md) · [制造条件与报告](visual.md) · [CAD 接口](cad-providers.md)

**想先看看结果？** 在解压后的文件夹里双击 `examples/report.html`，就能查看示例。填写打印条件可打开 `examples/setup.html`。这两页都可离线使用，无需安装 Python 或 CAD。

## 1　安装到当前用户

建议使用 **64 位 Python 3.11**。安装器要求至少 3.11，其他版本可能缺少预编译的几何依赖。已实测 Windows x64，macOS 和 Linux 的命令供参考。

解压完整安装包，进入能看到 `install.py` 和 `skills` 的文件夹，在这里打开终端。Windows 可在文件夹空白处右键选择“在终端中打开”，使用 PowerShell。

**Windows · PowerShell**

```powershell
python -I -B -X utf8 install.py
```

**macOS · Linux**

```sh
python3.11 -I -B -X utf8 install.py
```

首次安装需要联网下载几何依赖，可能需要几分钟。安装器为 SimpleCAM 创建独立环境，后续使用无需手动激活。另有两个选项可按需使用。

- **没有网络或想先试用**　给安装命令加 `--lite`，可填写制造条件、做初步规划、查看已有报告。检查 STEP、运行 CAD 演示或复核 CAD 回件需要几何版。
- **使用其他 Agent**　给安装命令加 `--target "$HOME/my-agent/skills"` 可换安装位置。安装器在该目录下创建 `simplecam`。把安装后的 `SKILL.md` 路径提供给 Agent。脚本集成可加 `--json` 读取 `path` 和 `runner`。

## 2　确认安装成功

安装结束会显示一行以 `doctor` 结尾的命令。使用默认位置时，可直接复制下面对应的一行。

**Windows · PowerShell**

```powershell
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

**macOS · Linux**

```sh
python3.11 -I -B "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

先看输出中的 `status`。几何版应显示 `geometry`，轻量版应显示 `lite`。遇到 `repair` 先按下方说明修复。`tools` 只列出能找到的外部工具。某个 CAD 显示 `false` 不影响独立 STEP 检查。

## 3　在自己的项目里使用

打开一个新的项目文件夹，在这里新开 Codex 会话。可以直接说

> 用 $simplecam 生成打印条件填写页，保存到当前项目。等我提供配置和 STEP 后，先检查零件能否打印，告诉我最需要处理的一项问题。

要手动生成填写页，可在项目文件夹打开终端，复制上面的自检命令，把末尾的 `doctor` 换成 `setup --html machine.html`。双击生成的 `machine.html`，确认设备、材料和公差假设，选择“导出配置 JSON”。把下载的 `simplecam-profile.json` 放回项目文件夹交给 Agent。预填公差仅供试算。

| 文件夹 | 用途 |
|---|---|
| 解压后的安装包 | 保留 `install.py` 和 `skills`，用于安装、修复或卸载 |
| 默认安装位置 `~/.agents/skills/simplecam` | 由安装器管理。往里面添加项目文件可能导致升级或卸载被拒绝 |
| 自己的项目文件夹 | 放模型、配置和报告，每次检查用新的输出目录 |

## 遇到问题

| 现象 | 下一步 |
|---|---|
| 找不到 Python | Windows 可试 `py -3.11 --version`，成功后把所有命令开头的 `python` 换成 `py -3.11`。macOS 或 Linux 请确认 `python3.11 --version` 可用 |
| 找不到 `install.py` | 回到解压后能直接看到该文件的目录，避免在压缩包内或 `skills` 子目录执行 |
| 创建环境或下载失败 | 核对 Python 版本和架构，确认有 `venv` 与 `ensurepip`。网络受限时参考下方离线方法 |
| Codex 没有识别技能 | 新开会话，确认安装用户与 Codex 用户一致。若指定过 `--target`，让 Agent 读取实际安装位置的 `simplecam/SKILL.md` |
| `geometry_required` 或 `missing_venv` | 运行下方升级命令，安装或恢复几何环境 |
| 找不到 CAD 工具 | 按所用工具检查 `sca --version`、`solidcraft-cli --version` 或 `cad --version`。text-to-cad 还需确认 `cad server status` |
| 报告出现 `dfm.missing` | 外部制造测量缺失。先查看已完成的局部检查。如已安装 text-to-cad，可将 `SIMPLECAM_CAD_PYTHON` 指向可导入 `cad.build123d` 和 `build123d` 的可信 Python 可执行文件 |
| 提示输出目录已存在 | 换一个新名称，例如从 `check-01` 改为 `check-02`，保留前一版做对照 |

## 升级、修复或卸载

在完整安装包目录中按需选择一条命令。升级使用新版安装包。macOS 和 Linux 把开头的 `python` 换成 `python3.11`。若自定义过安装位置，务必带上原来的 `--target` 参数。

| 目的 | 命令 |
|---|---|
| 升级或修复几何版、从轻量版切换到几何版 | `python -I -B -X utf8 install.py --upgrade` |
| 升级并保持轻量版 | `python -I -B -X utf8 install.py --upgrade --lite` |
| 移除受管的技能副本和专用环境 | `python -I -B -X utf8 install.py --uninstall` |

若现有安装未经此安装器管理，或文件已被改动，请保留旧目录、备份项目并改用新的 `--target`。卸载前先确认安装目录内没有要保留的内容。

## 离线安装几何版

在与目标机系统、处理器架构和 Python 版本一致的联网电脑上，进入安装包目录，下载预编译依赖。

```sh
python -I -B -X utf8 -m pip download --only-binary=:all: -r skills/simplecam/requirements.txt -d wheels
```

把完整安装包连同 `wheels` 文件夹复制到目标电脑。确认 `wheels` 与 `install.py` 在同一目录，再运行

```sh
python -I -B -X utf8 install.py --wheelhouse wheels
```

macOS 和 Linux 两条命令均使用 `python3.11`。已有轻量版时，在最后一条命令后加 `--upgrade`。离线包只覆盖 SimpleCAM 的几何依赖，外部 CAD 工具需自行准备。
