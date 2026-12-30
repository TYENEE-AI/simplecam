# Check a pin and bushing for the first time

[Home](../README.en.md) · [简体中文](guide.md) · [Installation help](../skills/simplecam/references/setup.en.md)

You have a 5 mm stock pin and a replaceable printed bushing. Only the bore may change. Open **`examples/report.en.html`** in the extracted folder. The first two steps work offline without installing anything.

## 1. Find the risk of a jam

Choose **Compare**. Look at the estimated clearance on the right. The original minimum is **−0.25 mm**. A negative value means the parts could interfere even when their axes line up.

![The bore changes from 5 to 5.375 mm. The minimum estimated clearance changes from negative to positive.](images/compare-en.png)

This design needs **0.05 to 0.60 mm** of clearance. Allowing for variation in the bore, pin and alignment leaves a feasible bore of 5.30 to 5.45 mm. The midpoint, 5.375 mm, yields **0.125 to 0.525 mm** of estimated clearance. These numbers depend on the [example assumptions](../skills/simplecam/assets/examples/bushing.json).

Why does the table still say “Open”? The **clearance calculation** passed. We still need measurements from a first print made under these conditions.

## 2. See how the parts go together

Choose **Assembly → Next**. Drag the slider to **Start**, then slowly back to **Seated**. Drag the model for a side view.

![Step 2 shows the blue bushing above the gray pin. The slider moves the bushing along the pin axis.](images/assembly-en.png)

The preview follows a declared straight path. Go back to **Checks** and look at **Will it stay in place?** and **Will it work?** Retention, service loads and the physical fit still need evidence. Zero blocked checks alone cannot clear a design for production.

## 3. Try your printer settings

Open **`examples/setup.en.html`**. Choose a printer and check the material, nozzle, plate and layer height against your slicer. You can enter custom dimensions for an unlisted machine.

![The left side shows usable space after margins. The right side has printer settings and an export button.](images/setup-en.png)

Click **Export profile JSON** and move `simplecam-profile.json` to your project folder. Leave it uncalibrated for an initial estimate. Exporting a profile leaves the example report unchanged.

After [installation](../skills/simplecam/references/setup.en.md), try the [prompt on the home page](../README.en.md). To use the command line instead, place a single-solid `part.step` in your **project folder** and run this command there. Examples assume the default install location. Use `python3.11` on macOS or Linux.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" inspect part.step --profile simplecam-profile.json --out check-01
```

Open `check-01/report.html` and verify the orientation and dimensions. The check uses the file orientation. An assembly also needs part relationships and insertion directions. Use `check-02` for your next run to keep the earlier results. Generated pages are mainly in Chinese. Ask your agent for an English summary.

## CAD

To rebuild the bushing, choose **one** installed CAD tool. This runs the selected application, which may download its own dependencies on first use.

| Tool | Command name | Local requirement |
|---|---|---|
| SimpleCADAPI | `simplecad` | `sca` |
| SolidCraft | `solidcraft` | `solidcraft-cli` |
| text-to-cad | `text-to-cad` | `cad` and its local service |

Run this in your project folder. Replace `simplecad` if using a different tool.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" demo simplecad --out demo-01
```

The command uses the sample process settings. Append `--profile simplecam-profile.json` to try your own. Choose a fresh output folder every time.

- **Read the proposal.** Open `demo-01/handoff/plan.html`. The workflow stops here if no size meets the requirements.
- **Review the result.** After a rebuild, open `demo-01/report.html`. Inside `demo-01`, find the original report in `control/report.html`, the CAD return in `transfer/` and verification records in `verified/`.
- **Bring your own design.** Agree on editable parameters with the CAD owner first. Rebuild only after the job explicitly permits it. See [file handoff](../skills/simplecam/references/exchange.en.md).

Check your own job files, native models and logs before sharing them. They may contain local paths and design details.
