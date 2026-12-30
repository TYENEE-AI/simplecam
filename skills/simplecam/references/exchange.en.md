# Request a CAD edit and check the result

[中文](exchange.md) · [Installation and troubleshooting](setup.en.md) · [Single parts and reports](visual.en.md)

**Only have a STEP file?** Start with a [single-part check](visual.en.md). To change dimensions or check an assembly, ask your agent to prepare a design case. SimpleCAM defines the allowed changes, the CAD tool edits the source, and SimpleCAM checks the returned geometry.

Open PowerShell in **your project folder**. These commands use the default installation path. On macOS and Linux, open Terminal and replace the leading `python` with `python3.11`. Use fresh output names for each run.

## Try a fit calculation without CAD

These commands read the bundled pin and bushing example and save the results in your project. Open `plan.html` to see why the bore needs adjusting. Generated pages use Chinese labels. The [report guide](visual.en.md) explains the controls in English.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" plan "$HOME/.agents/skills/simplecam/assets/examples/bushing.json" --out plan-01
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" report plan-01/report.json --html plan.html
```

The example uses assumed tolerances and has no physical pin model attached. You can stop here. The next steps require your own project, SimpleCAM with geometry support and a CAD tool that can edit the source.

## 1　Prepare a case and request

Give your agent the models, printer profile and functional requirements. Try this prompt.

> Use $simplecam to prepare case.json in this project. List the stock parts, editable parts, functions to preserve and acceptable fit ranges. Check the STEP, SHA-256 and assembly placement for each stock part. Tell me what is missing. Once confirmed, issue a request and edit only the parts it authorizes.

Ask the agent to follow the [case format](contract.md) (Chinese). Apply `machine` to the case and `material` only to the relevant custom parts. Check assembly transforms (`matrix_mm`) and print orientations (`rotation`). If you are still comparing concepts, start with [concept and decide](dfam.md) (Chinese).

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" handoff case.json --out job
```

Open `job/plan.html`. **If there is no `job/request.json`, stop here** and read `action` in `job/decision.json`. Otherwise, ask the CAD operator to check the part list in `outputs`, dimensions in `order.parameters` and the assembly and functional constraints. Keep the original case and request intact for verification.

## 2　Collect the model and editable source

This example assumes the request names `simplecad` as the `provider` and lists only `sleeve` in `outputs`. Wait until CAD has placed `sleeve.step` and `sleeve.py` in the project's `cad` folder. Then package the files.

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" pack-return job/request.json --part sleeve cad/sleeve.step cad/sleeve.py --out delivery
```

Supply one single-solid STEP and one native file per part. Repeat `--part` for each part, followed by its ID, STEP path and native file path, in that order. SimpleCAD and text-to-cad use `.py`. SolidCraft uses `.sc` or `.json`. The CAD operator keeps any additional source dependencies separately.

## 3　Check the result and decide what to do next

```sh
python -I -B -X utf8 "$HOME/.agents/skills/simplecam/scripts/run.py" receive case.json --request job/request.json --returned delivery/return.json --out review
```

Open `review/report.html`. Look for blockers and missing evidence first. Agents should read `next_step`, `loop_status` and `closed` in `review/result.json`. Each run produces a single candidate. Exit code 0 only confirms that the command ran successfully.

| Result | Next step |
|---|---|
| `verified_fit` | Only the fits in `closed` are confirmed. Check whether retention, loads, slicing or physical tests are still pending. |
| `rejected` or `incomplete` | Review the reasons, revise the design or supply evidence, then issue a new request. |
| Other states | Check the scope of the findings. `physical_release` is always `false`. |

If your previous accepted result is in `prior`, append both `--baseline prior/loop/case.json --previous prior/loop/review/report.json` to this run's `receive` command. Keep the old report and all referenced files. If a finding disappears, look for evidence that the retest passed.

## Connecting another agent

- Use one `design.cad.provider` per revision. Custom tools can use a stable ID such as `shop.cad`. `editable_parts` limits which custom parts can change. The required outputs are unbuilt custom parts plus those in `pending_rebuild`.
- The CAD owner confirms `auto` and `complete` for [driving dimensions](loop10.md) (Chinese). Enable automatic edits only when every use of a parameter is accounted for. Undeclared dependencies need human review.
- Use the [file schema](../assets/exchange.schema.json) and `job/return-template.json` for returns. Supply paths relative to and contained within the delivery folder, with SHA-256 digests. Verification recomputes the request, checks files, measures declared sections and reviews assembly. Digests establish file consistency only. Do not execute untrusted code.
- For more detail, see [CAD tools](cad-providers.md) and [routing and exit conditions](routing12.md) (both in Chinese).

Local jobs and logs can contain absolute paths. Review the request and share only the necessary files. Keep the full working directory private.
