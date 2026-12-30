# Install and troubleshoot SimpleCAM

[中文](setup.md) · [Printer and report](visual.en.md) · [Connect CAD](exchange.en.md)

**Want a preview first?** Open `examples/report.en.html` in the extracted folder to explore a sample report. Use `examples/setup.en.html` to enter printer settings. Both work offline without Python or CAD.

## 1　Install for your account

Use **64-bit Python 3.11** if available. The installer requires 3.11 or newer. Prebuilt geometry packages may be unavailable for other versions. Testing covered Windows x64. The macOS and Linux commands are provided for reference.

Extract the full archive. Open a terminal in the folder containing both `install.py` and `skills`. On Windows, right-click the background of that folder and select **Open in Terminal**. Choose PowerShell.

**Windows · PowerShell**

```powershell
python -I -B -X utf8 install.py
```

**macOS · Linux**

```sh
python3.11 -I -B -X utf8 install.py
```

The first installation downloads geometry dependencies and can take a few minutes. SimpleCAM manages a private Python environment. You can use it without activating that environment.

- **Offline or just exploring**　Add `--lite` to the install command to use forms, early planning and existing reports. STEP inspection, CAD demos and checking returned files require the geometry installation.
- **Other agents**　Add `--target "$HOME/my-agent/skills"` to install elsewhere. The installer creates a `simplecam` subfolder. Point the agent to its `SKILL.md`. For automation, add `--json` to read the installed `path` and `runner`.

## 2　Check the installation

The installer prints a command ending in `doctor`. For the default installation, copy the line for your platform.

**Windows · PowerShell**

```powershell
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

**macOS · Linux**

```sh
python3.11 -I -B "$HOME/.agents/skills/simplecam/scripts/run.py" doctor
```

Read `status` first. Expect `geometry` for the full installation or `lite` for the lightweight one. If you see `repair`, follow the upgrade instructions below. The `tools` list only checks for available entry points. A CAD app marked `false` does not prevent independent STEP checks.

## 3　Start a project

Open a new project folder and start a fresh Codex chat there. Try this request.

> Use $simplecam to check my printer settings. Once I give you a profile and a STEP file, check whether the part can be printed and tell me which issue to address first. Explain the results in English.

Use `examples/setup.en.html` for the English form. Confirm the printer, material and estimated tolerances, then choose **Export profile JSON**. Move the downloaded `simplecam-profile.json` to the project folder and give it to your agent. The initial tolerances are estimates.

The installer, generated pages and detailed reports use Chinese. If you prefer to generate your own form, run the check command above in your project folder, replacing the final `doctor` with `setup --html machine.html`. Open the resulting `machine.html`.

| Folder | What belongs there |
|---|---|
| Extracted package | Keep `install.py` and `skills` for maintenance |
| Installed skill at `~/.agents/skills/simplecam` | Program files only. Adding project files here can prevent upgrades and removal |
| Your project | Models, profiles and reports. Give each check a new output folder |

## Troubleshooting

| Symptom | Next step |
|---|---|
| Python is missing | On Windows, try `py -3.11 --version`. If it works, replace the leading `python` in each command with `py -3.11`. On macOS or Linux, check `python3.11 --version` |
| Cannot find `install.py` | Open a terminal directly in the extracted folder containing that file |
| Environment creation or download fails | Check the Python version and architecture and make sure `venv` and `ensurepip` are available. For restricted networks, see offline installation below |
| Codex cannot find the skill | Start a new chat under the account that installed it. If you set `--target`, point the agent to `simplecam/SKILL.md` under that location |
| `geometry_required` or `missing_venv` | Use the upgrade command to install or restore the geometry environment |
| CAD tool missing | Check `sca --version`, `solidcraft-cli --version` or `cad --version` for your chosen tool. For text-to-cad, also check `cad server status` |
| `dfm.missing` | External manufacturing measurements are unavailable. Check local results first. If text-to-cad is installed, set `SIMPLECAM_CAD_PYTHON` to a trusted Python executable that can import `cad.build123d` and `build123d` |
| Output directory exists | Keep the previous results for comparison and change the name from `check-01` to `check-02`, for example |

## Upgrade, repair or uninstall

Choose one command in the extracted package folder. For an upgrade, use the new package. On macOS or Linux, replace the leading `python` with `python3.11`. If you used `--target`, include the same option and path again.

| Goal | Command |
|---|---|
| Upgrade, repair or switch from lite to geometry | `python -I -B -X utf8 install.py --upgrade` |
| Upgrade and stay on lite | `python -I -B -X utf8 install.py --upgrade --lite` |
| Remove the managed skill and its private environment | `python -I -B -X utf8 install.py --uninstall` |

If the installation is unmanaged or contains edits, keep it intact, back up your work and use a fresh `--target`. Before uninstalling, check the installation folder for files you want to keep.

## Offline geometry installation

On an internet-connected machine with the same operating system, architecture and Python version, run this in the extracted package folder to download prebuilt dependencies.

```sh
python -I -B -X utf8 -m pip download --only-binary=:all: -r skills/simplecam/requirements.txt -d wheels
```

Copy the complete package and `wheels` folder to the destination computer. Place `wheels` next to `install.py` and run

```sh
python -I -B -X utf8 install.py --wheelhouse wheels
```

Use `python3.11` in both commands on macOS or Linux. For an existing lite installation, add `--upgrade` to the last command. The offline bundle covers SimpleCAM geometry dependencies. Prepare any external CAD tools separately.
