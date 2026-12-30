# SimpleCAM

[简体中文](README.md) · **English**　｜　[Illustrated guide](docs/guide.en.md) · [Installation and help](skills/simplecam/references/setup.en.md) · [Connect CAD](skills/simplecam/references/exchange.en.md)

**Will the parts fit after printing? Ask before you start modeling.**

SimpleCAM is a manufacturing and assembly skill for Codex and other agents. Give it your printer, material and the parts that must stay fixed. It estimates a feasible size range, checks the STEP returned by your CAD tool and shows what still needs a physical test.

![A 5 mm stock pin stays fixed. The example selects a 5.375 mm bore within an estimated 5.30 to 5.45 mm range.](docs/images/fit-en.svg)

## Try the example without installing anything

On GitHub, choose **Code → Download ZIP** and extract the archive. Open **`report.en.html`** in the `examples` folder with your browser. The GitHub file view shows the source code.

1. Choose **Compare** to see why a 5 mm bore can jam on a 5 mm pin.
2. Choose **Assembly**, go to step 2 and drag the slider to slide the blue bushing onto the pin.
3. Return to **Checks**. The estimated clearance is in range. Dimensions on the first print and retention still need checking.

To try your own settings, open **`setup.en.html`** in the same folder and export `simplecam-profile.json`. [Follow the screenshots →](docs/guide.en.md)

## Install for Codex

Use **64-bit Python 3.11**. Open a terminal in the extracted folder containing `install.py`. Run the two lines for your system to install the geometry dependencies and check the installation.

**Windows · PowerShell**

```powershell
python -I -B -X utf8 install.py
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

**macOS / Linux** (reference commands, tested on Windows x64 only)

```sh
python3.11 -I -B -X utf8 install.py
python3.11 -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

Look for `geometry` in `status`. The default location is `~/.agents/skills/simplecam`. You can inspect a single STEP solid without installing a CAD application. [Lite mode, offline installation, other agents, upgrades and removal](skills/simplecam/references/setup.en.md)

## Check your first part

Create a **project folder** and put a single-solid `part.step` and your exported `simplecam-profile.json` in it. Start a new Codex session there and send this prompt.

> Use $simplecam to inspect part.step with simplecam-profile.json. Keep the original files intact. Tell me in English which issue to address first and what to do next. Save an offline report in this project.

Still at the idea stage? Describe the function, mating parts and how to take them apart. Ask for options before modeling. With an editable design you can [authorize a specific CAD parameter change and check the result](docs/guide.en.md#cad). A STEP file alone lacks editable feature history.

## Scope

- Version 1.4 focuses on FDM printing and mechanical assembly. CAD applications, external manufacturing checks, load analysis and slicing tools are optional and separate. The example uses uncalibrated assumptions. Slice, measure and test the fit before relying on it. SimpleCAM does not start a printer.
- English examples and guides are included. Generated pages, some diagnostics and advanced references are primarily in Chinese. Ask your agent for an English summary.
- Reports can embed geometry, dimensions and project text. Review your files before sharing and keep the originals for rechecking.

[Agent instructions](skills/simplecam/SKILL.md) · [Report guide](skills/simplecam/references/visual.en.md) · [Tests](TESTING.md#english) · [Tools and data](THIRD_PARTY.md#english) · [Apache-2.0](LICENSE)
