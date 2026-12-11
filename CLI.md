**[English](CLI.md)** | [繁體中文](CLI.zh-TW.md)

# CLI and AI agent guide

For agent operating instructions, read [SKILL.md](SKILL.md). See also the
[feature catalog](FEATURES.md) and [maintenance guide](MAINTENANCE.md).

The CLI, HTML UI and authenticated loopback API use the **same Service operations**,
validation, catalog and durable queue. No GPU/model is loaded by the CLI itself.
Commands start the background Hub if needed. Use the same `--data` and `--port`
as your UI; global flags go **before** the command.

```powershell
tela-hub --data G:\tela\tela_hub\hub_data --port 8765 start
tela-hub capabilities
tela-hub catalog
```

`capabilities` returns JSON with every operation's required/optional arguments,
mutation flag and the current task catalog. Catalog entries include `label_en`,
`help_en`, media roles (`categories`, `min`, `max`), applicable `form.fields`,
prompt templates and defaults. Use the task **key**, not its translated label.
The catalog currently contains 23 generation/VLM modes and four maintenance modes.

Normal commands return JSON on stdout. Errors return `{"error":"message"}` on
stderr and exit 1; interrupted CLI sessions exit 130. `--help` is plain text;
`jobs logs --follow` streams raw log text. Stopping a CLI process or closing the
browser does not cancel a submitted job.

## Requests without shell quoting problems

Prefer UTF-8 JSON files, especially in PowerShell:

```powershell
tela-hub batches plan --file .\plan.json
tela-hub call batches.plan --file .\plan.json
tela-hub call batches.plan '@.\plan.json'
Get-Content -Raw -Encoding UTF8 .\plan.json | tela-hub call batches.plan '@-'
```

Every operation from `capabilities.operations` is available with `call OP`.
Its positional argument is a JSON object, `@FILE`, or `@-` for stdin.
This includes new modes without waiting for a dedicated CLI subcommand.
JSON request paths refer to the **Windows Hub host**, not the remote GPU machine.
Hub transfers selected assets to the target automatically.

## UI / CLI coverage

| UI capability | CLI |
|---|---|
| All generation modes and Cartesian batches | `catalog`, `batches plan --file` |
| Machine setup, connectivity, dispatch pause | `machines save --file`, `check ID`, `pause ID [--resume]` |
| Import / scan / filter assets | `assets import PATH --category CATEGORY [--name NAME]`, `scan --root PATH`, `list` |
| Edit / rename / delete assets | `assets edit ID --revision N --description-file FILE [--scene-file FILE]`, `rename`, `delete` |
| Generate selected image prompts | `batches.plan` with `character_prompt` or `motion_prompt` |
| Fill all missing prompts | `assets fill-prompts --machine ID [--cpu]` |
| Draft review, queue, interrupt, reorder | `batches get`, `enqueue`, `cancel`, `delete`, `reorder` |
| Individual final prompt / seed edits | `jobs edit ID --revision N --prompt-file FILE --seed N` |
| Individual storyboard edits | `jobs edit ID --revision N --shots-file FILE` |
| Progress, elapsed seconds, incremental logs | `jobs get`, `batches get`, `jobs logs [--follow]` |
| Final output and comparison files | `jobs results ID` |
| Name and add any finished media / RefMod | `jobs import-result ID --name NAME [--category CATEGORY] [--artifact FILE]` |
| Recent results pagination | `batches list --status succeeded --newest --offset 0 --limit 12` |
| Clear completed history, retain finals | `batches clear-completed` |
| Tela / Hub installation or updates | `maintenance prepare KIND --machine ID [--file OPTIONS.json]`, then `maintenance enqueue PREVIEW_ID` |
| Model inspection / installation | `models check --machine ID [--model MODEL_ID ...]`, then `maintenance enqueue PREVIEW_ID` |
| Windows login startup | `autostart enable`, `disable`, `status` |

Asset categories: `ref_char`, `ref_pics`, `ref_vids`, `ref_voice`, `ref_masks`,
`ref_mods`. Lists keep their original JSON-array shape. Optional filters:

```powershell
tela-hub assets list --category ref_pics --search teacher --offset 0 --limit 20
tela-hub batches list --machine gb10 --status failed --newest --limit 12
```

`--limit 0` returns an empty array. Omitted limits return all matching records.
A page size of 12 matches the UI. Count records before paging if a total is needed.

## Plan → inspect → edit → enqueue

This example creates every scene image × motion video combination (2 × 2 = 4).
Replace IDs with values from `assets list` and `machines list`:

```json
{
  "kind": "motion",
  "machine": "local",
  "name": "Motion tests",
  "images": ["IMAGE_A", "IMAGE_B"],
  "sources": ["VIDEO_A", "VIDEO_B"],
  "megapixels": 1.2,
  "aspect_ratio": "9:16",
  "chunk_seconds": 10,
  "overlap_seconds": 3,
  "pose_priority": true,
  "seed": null
}
```

`seed: null` freezes an independent random seed for every output. An integer fixes
all output seeds. Output geometry uses cropping without stretching. Use
`aspect_ratio: "original"` to preserve the source ratio (image ratio for Lip Sync).
The draft includes actual native/final dimensions, expanded prompts and seeds.
Prompt text is free-form; no six-section format is required. For Motion/Swap,
provide asset character descriptions or an explicit `prompt`.

```powershell
tela-hub batches get BATCH_ID
tela-hub jobs get JOB_ID
tela-hub jobs edit JOB_ID --revision 1 --prompt-file .\final-prompt.txt --seed 42
tela-hub batches enqueue BATCH_ID
tela-hub jobs logs JOB_ID --follow
tela-hub jobs results JOB_ID
```

Read the current revision before every asset/job edit. Stale revisions fail rather
than overwriting newer edits. Jobs are editable only before dispatch. Retrying a
dispatched job preserves its frozen settings, engine and helper bundle.
`jobs get` exposes `remote.progress` and `elapsed_seconds`; execution time excludes
queue wait. Historical estimates are marked `elapsed_estimated`.

## Other batch recipes

Merge these values with `machine`, `name` and applicable resolution/seed fields.
Not every mode accepts every option; use the catalog's form metadata and defaults.

| Task key | Input arrangement |
|---|---|
| `swap` | `images` from ref_char × `sources` from ref_vids |
| `lip` | `images` from ref_pics × `sources` from ref_voice; long audio is segmented |
| `reference_video`, `talking_video` | `images` × `voices`; `options.audio: "selected"` locks each original audio track |
| `keyframe_video`, `pi_video` | `options.first_frame_ids` × `options.last_frame_ids`; one end may be omitted |
| `multi_reference`, `native_long_video`, `reference_cache`, `flow_sampler`, `anyflow_video` | Selected `images`, `sources`, `voices` guide one output together |
| `image` | Optional reference `images`, a prompt; no duration or segment fields |
| `viggle_swap`, `viggle_edit` | Character/edit images and exactly one source video |
| `refmod_build` | Any images/videos/audio, up to 256 combined; `options.name` names the auto-imported RefMod |
| `refmod_render` | `options.refmods: ["asset:REFMOD_ID"]`, optional media references |
| `storyboard` | `options.shots` array or object with a shots array; optional shared references |
| `inpaint` | `options.canvas_id` and `options.mask_id`, optional identity references |
| `facefix` | One `sources` video, optional face `images`; automatic SAM3.1 or manual mask |
| `upscale` | One image or one video; e.g. `options.upscaler: "relayvsr:x2"` |
| `character_prompt`, `motion_prompt` | `images` from ref_char or ref_pics respectively; one VLM load for the batch |

First/last Cartesian example (four outputs):

```json
{
  "kind": "keyframe_video", "machine": "local", "seconds": 5,
  "megapixels": 1.2, "aspect_ratio": "9:16", "seed": null,
  "options": {"first_frame_ids": ["A", "B"], "last_frame_ids": ["C", "D"], "audio": "none"}
}
```

Image × locked audio example:

```json
{
  "kind": "talking_video", "machine": "gb10", "seconds": 10,
  "images": ["IMAGE_A", "IMAGE_B"], "voices": ["AUDIO_A", "AUDIO_B"],
  "options": {"audio": "selected"}
}
```

For full-length segmented talking videos, choose `lip` and supply the long audio
IDs as `sources`. Native Talking Head / I2V use the requested `seconds` duration.
Generated audio is selected by `options.audio: "generate"`. Talking Head and I2V
require audio. Lip Sync uses the existing soundtrack.

Automatic FaceFix example:

```json
{
  "kind": "facefix", "machine": "local",
  "images": ["FACE_REFERENCE_ID"], "sources": ["TARGET_VIDEO_ID"],
  "megapixels": 1.2, "aspect_ratio": "original",
  "options": {"auto_mask": "sam3", "mask_prompt": "face", "sam3_threshold": 0.5, "audio": "forced"}
}
```

For a manual mask, use `options.auto_mask: "manual"` and `options.mask_id`.
Legacy `options.canvas_id` remains available. Reference assets within shots and
RefMod options use `asset:ASSET_ID`, not a GPU machine's private file path.

## Results, interruption and cleanup

```powershell
tela-hub jobs import-result JOB_ID --name "My finished video" --category ref_vids
tela-hub jobs import-result JOB_ID --name "Comparison" --artifact comparison.mp4
tela-hub assets rename ASSET_ID --revision 1 --name "New name"
tela-hub assets delete ASSET_ID --revision 2
tela-hub batches cancel BATCH_ID
tela-hub jobs retry JOB_ID
tela-hub batches reorder BATCH_ID_2 BATCH_ID_1
tela-hub batches clear-completed
```

Deleting active work interrupts it and preserves a visible interrupted history,
including partial final results. Deleting a terminal history removes its logs and
intermediate work; final outputs stay flat in `results/ID.ext` and
`results/ID_compare.mp4`. Successful history can be cleared in bulk. Library
imports keep independent copies. Asset deletion hides it from new selections and
preserves frozen inputs used by old jobs. Importing the same content/category can
restore it. No missing final output is silently regenerated.

## Version-confirmed maintenance

```powershell
tela-hub maintenance prepare update_tela --machine gb10
tela-hub maintenance prepare update_hub --machine local
tela-hub models check --machine local
# Review the returned version/models and preview id, then enqueue that preview:
tela-hub maintenance enqueue PREVIEW_ID
```

`--file` on `maintenance prepare` reads the **options object**, e.g.
`{"version":"v0.5.19","cuda":"cu128"}`. Model subset IDs come from the inspection's
`models.items[].id`. Inspections expire after twelve hours or machine changes.
Maintenance joins the ordinary machine queue and never requires a draft prompt.

## HTTP clients

The server binds to loopback. Read `/api/bootstrap` locally for the token, then
send `POST /api/call` with `X-Hub-Token` and
`{"op":"batches.plan","args":{...}}`. Success returns `{"result":...}`; errors
return `{"error":"message"}` and a non-2xx status. Do not expose the token or Hub
port to the LAN; the Windows Hub reaches GPU machines through SSH.

## VRAM budgets and individual queue items (0.6)

The draft review page has a **VRAM cap (GiB)** field. Blank means no explicit cap:
Tela manages its memory automatically. Apply it to pending jobs, or enqueue to
save the edited value automatically. Individual prompt editors can set a different
cap. Upscale has its own resource editor; VLM, maintenance and RefMod baking do not
show an unsupported control. Running jobs keep their dispatched settings.

This is the Tela generation budget, not a process-wide GPU memory limiter. In
particular, FaceFix SAM3 preprocessing has its own memory use.

```powershell
tela-hub batches resources BATCH_ID --vram-gb 16
tela-hub batches resources BATCH_ID --unlimited-vram
tela-hub jobs edit JOB_ID --revision 1 --vram-gb 12.5
tela-hub jobs edit JOB_ID --revision 2 --unlimited-vram
tela-hub jobs skip JOB_ID --revision 3
tela-hub jobs cancel RUNNING_JOB_ID --revision 1
```

`batches.resources` changes only undispatched, non-skipped jobs. `jobs.edit`
accepts `vram_gb`: a positive number or null for automatic management; omission
preserves the current value. `batches.plan` accepts the same top-level field.
`catalog.tasks[KIND].vram_budget_supported` indicates applicability.

Use **Skip job** before dispatch or **Interrupt job** during execution. Both
preserve the item and leave other jobs scheduled. A skipped item has status
`cancelled` plus `skipped: 1`; **Restore job** / `jobs retry` restores an
undispatched item without contacting a renderer. Successful remaining jobs can
finish the group successfully; skipping every item leaves a cancelled group.
Interrupting a dispatched item preserves partial committed outputs for viewing.

## Use files outside the asset library

Files do not need to exist in the library beforehand. Import any readable local
or shared-folder file on the Hub host, then use the returned IDs. Imports make
managed, deduplicated copies, so later moving the originals does not break frozen
jobs. Hub uploads those copies when dispatching to an SSH machine.

```powershell
$telaPicture = tela-hub assets import 'D:\incoming\person.png' --category ref_pics | ConvertFrom-Json
$telaVideo = tela-hub assets import 'D:\incoming\motion.mp4' --category ref_vids | ConvertFrom-Json
@{
  kind = 'motion'
  machine = 'local'
  images = @($telaPicture.id)
  sources = @($telaVideo.id)
  prompt = 'Animate the reference person following the source video pose and timing.'
  vram_gb = $null
} | ConvertTo-Json -Depth 10 | Set-Content -Encoding UTF8 .\external-plan.json
tela-hub batches plan --file .\external-plan.json
```

Use a discovered SSH machine ID instead of `local` for GB10. Read the returned
batch/jobs, then enqueue when ready. Description/scene sidecars are read during
import; an explicit prompt can also be supplied as above. For `lip`, import audio
with category `ref_voice` and place its ID in `sources`. Native Talking Head uses
`voices` instead.

Planning consumes asset IDs, not raw paths or HTTP URLs. A path that exists only
on the GPU machine must first be made readable to the Hub host; `assets import`
does not download arbitrary URLs. Repeat custom `--data` / `--port` flags on every
command. See [SKILL.md](SKILL.md) for the agent workflow.
