# SimpleCAM

**简体中文** · [English](README.en.md)　｜　[看图上手](docs/guide.md) · [安装与排障](skills/simplecam/references/setup.md) · [连接 CAD](skills/simplecam/references/exchange.md)

**在画零件之前，先问一句，打印出来能装上吗？**

SimpleCAM 是给 Codex 和其他 Agent 使用的制造与装配检查技能。告诉它你的打印机、材料和哪些零件不能改，它会先算出可用的尺寸范围。CAD 工具改完模型后，它再从 STEP 复查，并把还需实测的地方标出来。

![导套示例。保留直径 5 毫米的标准销，在示例推算的 5.30 至 5.45 毫米范围内选取 5.375 毫米的孔径。](docs/images/fit-zh.svg)

## 先看效果，无需安装

从 GitHub 的 **Code → Download ZIP** 下载并解压。在 `examples` 文件夹双击 **`report.html`**，用浏览器打开。GitHub 文件页只显示源码。

1. 点 **版本对照**，看为什么同为 5 mm 的销和孔可能卡住。
2. 点 **装配预演**，切到第 2 步，拖动滑块把蓝色导套装到销上。
3. 回到 **检查结果**。预计间隙已经合适，首件尺寸和固定方式仍要确认。

想换成自己的设备？打开同一目录的 **`setup.html`**，选好打印条件，导出 `simplecam-profile.json`。[跟着图做一次 →](docs/guide.md)

## 安装到 Codex

准备 **64 位 Python 3.11**。在解压后能看到 `install.py` 的文件夹打开终端，按系统复制一组命令。第一行下载几何依赖并安装，第二行自检。

**Windows · PowerShell**

```powershell
python -I -B -X utf8 install.py
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

**macOS / Linux**（参考命令，已实测平台为 Windows x64）

```sh
python3.11 -I -B -X utf8 install.py
python3.11 -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

看到 `status` 为 `geometry` 即可开始。默认安装到 `~/.agents/skills/simplecam`。没有外部 CAD 也能检查单件 STEP。[轻量版、离线安装、其他 Agent、升级或卸载](skills/simplecam/references/setup.md)

## 第一次用自己的模型

新建一个**项目文件夹**，放入单件 `part.step` 和刚导出的 `simplecam-profile.json`。在这里新开 Codex 会话，发送下面这句话。

> 用 $simplecam 按 simplecam-profile.json 检查 part.step。保留原文件，先告诉我最值得处理的一个问题和下一步。把可以离线看的报告放在当前项目里。

只有想法也可以开始。告诉 Agent 零件要做什么、和什么配合、怎么拆，先比较分件与连接方案。有可编辑工程时，可[授权 CAD 调整指定参数并复验](docs/guide.md#cad)。仅凭 STEP 无法恢复参数历史。

## 使用范围

- 1.4 侧重 FDM 打印和机械装配。CAD、外部制造测量、载荷分析及切片工具按需另配。示例尺寸基于未标定的假设，实际使用还要切片、测量和试装。SimpleCAM 不启动打印机。
- HTML 可能包含模型、尺寸和项目文字。分享自己的报告前请先检查内容，保留原始工程用于复核。

[Agent 入口](skills/simplecam/SKILL.md) · [工程参考](skills/simplecam/references/workflow.md) · [测试](TESTING.md) · [外部工具与数据](THIRD_PARTY.md) · [Apache-2.0](LICENSE)
