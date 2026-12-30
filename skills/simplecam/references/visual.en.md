# From printer settings to your first report

[中文](visual.md) · [Installation and troubleshooting](setup.en.md) · [Assemblies and CAD revisions](exchange.en.md)

**Already have a report?** Double-click `report.html` and skip to step 3. The pages work offline in a browser with JavaScript enabled. The command-line tool generates pages in Chinese. The download includes an English form and sample report in `examples/setup.en.html` and `examples/report.en.html`.

Open PowerShell in **your project folder**. These commands use the default installation path. On macOS and Linux, open Terminal and replace the leading `python` with `python3.11`. Use fresh output names for each run.

## 1　Set up the printer

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" setup --html machine.html
```

Double-click `machine.html` or open the English form. Check these three items against your slicer.

1. **Printer.** On a multi-tool machine, select the mode used for this part. If your model is missing, choose “Custom FDM” and enter the XYZ build volume for that mode. The displayed usable area already excludes margins on all four sides.
2. **Process.** Check the filament, plate, nozzle and layer height. Treat wall and base thickness suggestions as preliminary. Check the actual toolpaths, material and loads.
3. **Margins & fit tolerances.** For holes and shafts, enter the deviation of the full diameter. For offset, enter the shift between centers. Specify the desired clearance separately. The initial values are uncalibrated estimates.

Click “Export profile JSON” (导出配置 JSON) and move `simplecam-profile.json` from Downloads to your project folder. To edit it later, generate a prefilled form.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" setup --profile simplecam-profile.json --html revised.html
```

## 2　Check one STEP solid

Place a single solid named `part.step` next to the profile. Run this command with the [geometry installation](setup.en.md).

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" inspect part.step --profile simplecam-profile.json --out first-check
```

Open `first-check/report.html`. The check uses the orientation in the file and covers overall dimensions, volume and local geometry. To specify a print orientation, check assembly or request a CAD edit, use a [design case](exchange.en.md).

## 3　Identify the first thing to fix

| Tab | What to look for |
|---|---|
| Findings (检查结果) | Resolve blockers first, then collect missing evidence. Counts refer to checks. Select a finding to see the related parts. Blue marks the selected part. Orange circles show declared interface centers. Actual collisions may occur elsewhere. |
| Compare (版本对照) | Review changes in fit budgets and dimensions within one project. Only current geometry is shown. If an earlier finding disappears, check for a change in coverage and look for evidence that the retest passed. |
| Assembly (装配预演) | Step through the supplied sequence. If translation paths are available, drag the slider. Rotation, snap deflection, retention and collisions along the full path need separate verification. |

Drag the model or use arrow keys to rotate. Press plus or minus to zoom. Use 单看选中件 to isolate the selected part and 复位 to reset the view.

**Compare two checks (optional)**　After revising the part, keep the same project name and repeat step 2 with `second-check` as the output folder. Then generate `compare.html`.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report second-check/review/report.json --case second-check/case.json --previous first-check/review/report.json --html compare.html
```

To view just the saved findings, omit `--case` and `--previous`.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report first-check/review/report.json --html summary.html
```

**Before sharing**　`--case` reads local model files referenced by the case. Use trusted cases only. Missing files, failed integrity checks, missing geometry dependencies or large meshes can leave parts out of the preview. Review the HTML for project names, findings and embedded geometry before sharing. The page cannot start a print.

**Need measured tolerances?** Ask your agent to follow the [gauge workflow](gauges.md) (Chinese). Check the coupons, presets and sliced output, create a measurement page with `gauge-form`, then validate and store the results with `calibrate` after a physical fit test. Exporting a profile leaves the measurement library unchanged.
