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
| `inpaint` | `options.canvas_id` or `options.canvas_ids`, plus a mask ID or SAM3.1 keyword |
| `facefix` | Each face in `images` × each video in `sources`. Face images are optional |
| `upscale` | One job per image or video, e.g. `options.upscaler: "relayvsr:x2"` |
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

Use `--task-only` (API `task_only: true`) to keep new inputs out of the library for jobs with file inputs. Managed input copies remain on disk. For Inpainting, `--mask-prompt` selects SAM3.1 (API `options.auto_mask="sam3"` and `options.mask_prompt`). Use English keywords for one existing object. Do not combine with a manual mask.

```powershell
tela-hub batches plan --machine local --kind facefix --image face.png --video a.mp4 --video b.mp4 --task-only
tela-hub batches plan --machine local --kind inpaint --canvas a.png --canvas b.mp4 --mask-prompt "red shirt" --prompt "Change the shirt to blue." --task-only
tela-hub batches plan --machine local --kind upscale --image a.png --video b.mp4 --task-only
```

### Machine defaults and H3 character sheets

```powershell
tela-hub machines set-default-vram local --vram-gb 29
tela-hub machines set-default-vram local --unlimited-vram
tela-hub batches plan --machine local --kind character_designer --image lady.png
tela-hub batches plan --machine local --kind character_designer --image lady.png --options-file sheet.json
```

The first command sets a budget for future drafts. The second restores automatic allocation. Explicit job budgets override the machine default. Existing jobs retain their settings.

For six expressions, use `{"designer":{"style":"photo","use_layout_image":true,"state":{"expression_sheet":true}}}` in `sheet.json`. See `catalog.tasks.character_designer.designer` for views, presets, styles and roles. Supply up to three ordered part images with `--secondary-image`. The character is Picture 1. The optional guide precedes the part images. Use `designer.preview` with the same `designer` and the number of part images in `references` for prompt, size and layout.

FaceFix Pro uses `--kind facefix_pro`. Set `--preview-only` to render tracking overlays and a separate mask. Use `--tracking-id` with that job ID for a repair on the same machine. Defaults include a 200 px face height limit and VOSR2. Set `--max-face-px 0` for all face sizes or `--no-vosr2` if the optional enhancement node is missing.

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

Files do not need to exist in the library beforehand. Version 0.7 supports direct
paths through the flags or `files` object below. The two-step `assets import`
workflow remains available when you want to manage library entries explicitly. Imports make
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

The `images` / `sources` / `voices` arrays still contain asset IDs; external paths
belong in the CLI flags or `files`. A file that exists only on the GPU machine
must first be made readable to the Hub host. HTTP URLs are not downloaded. Repeat custom `--data` / `--port` flags on every
command. See [SKILL.md](SKILL.md) for the agent workflow.


## Direct external paths (0.7)

No preliminary import command or ID lookup is required:

```powershell
tela-hub batches plan --kind motion --machine gb10 --image "D:\incoming\person.png" --video "D:\incoming\motion.mp4" --prompt "Follow the source pose and timing." --vram-gb 16
tela-hub batches plan --kind lip --machine local --image "D:\incoming\speaker.png" --audio "D:\incoming\long speech.wav" --prompt "Speak in sync with the supplied audio."
tela-hub batches plan --kind talking_video --machine local --image "D:\incoming\speaker.png" --audio "D:\incoming\speech.wav" --audio-mode selected --seconds 10 --prompt "One speaker facing the camera."
tela-hub batches plan --kind keyframe_video --machine local --first-frame "D:\incoming\start.png" --last-frame "D:\incoming\end.png" --seconds 5
```

By default these commands import inputs and return a **draft**. Add `--enqueue`
to submit it in the same invocation. If submission fails after planning, the JSON
error includes `batch_id` and `phase: "enqueue"`; inspect that batch instead of
rerunning the plan and creating duplicates.

| Flag | Automatic destination |
|---|---|
| `--image PATH` | ref_char for Swap / character VLM; ref_pics otherwise |
| `--video PATH` | Video sources, or the Inpainting canvas |
| `--audio PATH` | Lip Sync audio sources; other applicable modes' voice references |
| `--first-frame PATH`, `--last-frame PATH` | FL2VA / pi-H3 keyframes |
| `--canvas PATH`, `--mask PATH` | Repeat canvas for Inpainting. One shared manual mask |

Repeat image/video/audio/keyframe flags for multiple files; existing Cartesian
rules still apply. The task catalog decides which inputs are applicable.
`--audio-mode selected` preserves a track; `generate` uses it as conditioning.
Motion / Swap need image descriptions, sidecars or an explicit `--prompt` /
`--prompt-file`. VLM prompt tasks accept image paths too.

Use `--name`, `--seed`, `--megapixels`, `--aspect-ratio`, `--seconds`,
`--chunk-seconds`, `--overlap-seconds`, `--vram-gb` / `--unlimited-vram` and
`--options-file OPTIONS.json` as applicable. Flag values override matching values
in `--file`; extra file flags append to its file lists. The options file is a
native-options object, not a full plan.

The shared `batches.plan` API accepts the same paths in `files`:

```json
{
  "kind": "talking_video",
  "machine": "local",
  "seconds": 10,
  "files": {
    "images": ["./speaker.png", "./second speaker.png"],
    "audio": ["./speech.wav"]
  },
  "options": {"audio": "selected"}
}
```

```powershell
tela-hub batches plan --file .\incoming\plan.json --enqueue
tela-hub call batches.plan --file .\incoming\plan.json
```

CLI flag paths resolve from the current directory. Relative `files` paths in a
JSON file resolve from that JSON file's directory (also for generic `call`);
inline JSON/stdin use the current directory. Direct HTTP/API callers must supply
absolute paths on the **Hub host**. Each `files` field accepts a path or a list;
Inpainting accepts multiple canvases. Supply at most one manual mask. Valid fields are `images`, `videos`, `audio`,
`first_frames`, `last_frames`, `canvas` and `mask`. They may be mixed with existing
ID arrays in the same request, with those IDs placed before imported references.

All paths and role types are checked before imports. A later decode or task
validation error may leave successfully imported, deduplicated assets available
for reuse, but creates no batch and dispatches no work. Imports preserve existing
manual descriptions. Frozen jobs reference managed copies, and SSH dispatch
uploads those copies. `capabilities.external_files` exposes this contract to agents.

## Draft Prompt Enhance

```powershell
tela-hub catalog
tela-hub batches enhance DRAFT_ID --route auto --machine local --brief-file story.txt
tela-hub batches get DRAFT_ID
```

By default, successful prompts update unchanged drafts automatically. Wait for completion and check each item’s `enhancement.applied` and `config` before enqueueing. For manual approval, add `--review-only` (API `auto_apply: false`) to `batches enhance`, then use `batches apply-enhancements DRAFT_ID --job JOB_ID` on reviewed items.

Use the original draft ID throughout. For motion, swap or lip without existing image descriptions, the default draft uses a generic starting prompt and keeps asset descriptions blank. `batches enhance` returns a separate VLM queue group. Both commands accept repeated `--job` to limit the operation to draft items. Omit it for all eligible items. An optional `--brief` or UTF-8 `--brief-file` supplies story direction. The VLM machine defaults to the render machine. Pick a route ID from `catalog.tasks[KIND].story_routes`. For example, choose `drama15`, `comedy18`, `pov20` or `scene` for reference video.

API operations are `batches.enhance` and `batches.apply_enhancements`. Both accept `id` and optional `ids` (draft job IDs). The former also accepts `machine`, `route` and `brief`. Inspect `jobs[].enhancement` on the original draft for status, worker group, stale flag, observations, story and per-shot prompts in `result`. On partial failure select only items with valid proposals. Applying a selection is atomic and preserves seeds, shots and resource settings. Rendering requires a separate enqueue.

Use `tela-hub batches enhance DRAFT_ID --auto-enqueue` or `auto_enqueue: true` with automatic application for the entire draft. Queuing requires every suggestion to be applied to the expected revision.

## Pose batches and LoRAs

Use batches.align_pose with the Motion batch id and revisions mapping selected job IDs to current revisions. Methods are ideogram (ViTPose), outline, controlnet and h3. Enable enhance and auto_enqueue for the full chain. Both default to false. Inspect machines.loras with the machine id and pass compatible files as options.lora, e.g. `["example.safetensors:0.6:fold"]`.

## Read and add library content

Use `capabilities.asset_categories` for accepted extensions. Categories are
`ref_char` (characters), `ref_pics` (people/scenes), `ref_vids` (motion),
`ref_voice` (speech), `ref_masks` and `ref_mods` (RefMod weights).
Search by name, ID, description, scene, tag or collection. Read an asset before
reusing its ID. The original media is available through `assets.read` at
`media_path` relative to the active Hub loopback URL. Use a new local output
path for a checksum-verified copy. Never modify the internal blob store.

~~~text
tela-hub assets list --category ref_pics --search portrait --limit 20
tela-hub assets read ASSET_ID --output review.png
tela-hub assets add portrait.png --category ref_pics --description-file portrait.txt --scene "Window light"
tela-hub assets usage ASSET_ID
tela-hub batches plan --kind image_edit --machine local --image-id PRIMARY_ID --secondary-id STYLE_ID --prompt-file edit.txt
~~~

`assets add` and `assets import` both use `assets.import`. Supply an absolute
Hub-host path in API JSON. Initial `description` and `scene` override sidecar
text on new imports. Identical content in a category reuses its ID and preserves
existing text. Use `assets edit` with a fresh revision to change it. Use
`--source-id` for motion videos or Lip audio and `--voice-id` for voice references.
Use `jobs import-result` to add an existing output directly to the library.

## Studio commands for agents

Use `capabilities` to discover Service operations and `catalog` for task roles,
`lora_modes`, `spectral_modes`, `pose_methods` and `upscalers`. An empty LoRA
list in a task definition means the Hub UI offers no LoRA for that task.
Use `call OP --file request.json` for other operations including `batches.bulk`,
`stories.start`, `comfy.templates` and `comfy.check`.

- Inspect `machines h3-models MACHINE`, `machines loras MACHINE` and
  `models check --machine MACHINE`. Use the returned worker path for
  `--lora "PATH:0.6:fold"`. Confirm architecture compatibility. For a move,
  `machines set-comfy-root MACHINE --path WORKER_DIRECTORY` sets the folder
  containing models. Use `--clear` for Tela only. Changing this setting requires
  an idle machine and affects new plans. Check Tela first, then read-only ComfyUI.
  Exclude installed models and review conflicts. Preview desired downloads
  with repeated `--model ID` before `maintenance enqueue PREVIEW_ID`.
- Use `image` for zero or one reference per output. Multiple `--image` values
  produce separate jobs. For `image_edit` or `ideogram_edit` supply one
  `--image`, then ordered `--secondary-image` paths and `--image-count N`.
  Use `ideogram` for text only. ControlNet accepts one `--control-image` or
  `--video` as guide, plus optional `--image` references. Use `dub` and
  `extend` with `--video`. Use `--spectral on` only on compatible tasks and
  `--upscaler seedvr2-7b:x2` for the separate Upscale task.
- `batches align-pose BATCH --job ID:REVISION --method ideogram` schedules
  alignment immediately. Repeat `--job` or use `--all` or `--failed`.
  Add `--enhance` to enhance and apply prompts. Add `--auto-enqueue` only
  for explicitly requested automatic rendering. Inspect the original
  `batches get BATCH` for each job's `pose_alignment.status`, `phase`,
  `guide_id` and `skeleton_failed`. Consider `--method outline` for failed
  skeleton detection. Review the original, guide and aligned images before
  manual enqueue. `jobs pose-image JOB --revision REV --choice original`
  immediately restores the original on a draft. Use the new revision with
  `--choice aligned` to reapply. Switching stops pending pose automation.
- `jobs regenerate JOB` makes an editable draft with a new seed by default.
  Review and edit the new draft before dispatch. Use `--same-seed` to preserve
  the seed. `batches enhance BATCH --auto-enqueue` requires the entire draft.

~~~text
tela-hub machines loras local
tela-hub machines h3-models local
tela-hub models check --machine local
tela-hub batches plan --machine local --kind ideogram_edit --image base.png --secondary-image style.png --image-count 2 --prompt-file edit.txt
tela-hub batches plan --machine local --kind controlnet --control-image guide.png --image person.png --control-strength 0.8 --prompt-file motion.txt
tela-hub batches plan --machine local --kind extend --video start.mp4 --anchor-frames 39 --seconds 8 --prompt-file continuation.txt
tela-hub batches plan --machine local --kind upscale --video clip.mp4 --upscaler seedvr2-7b:x2
tela-hub batches align-pose BATCH_ID --job JOB_ID:3 --method outline --enhance
tela-hub jobs pose-image JOB_ID --revision 5 --choice original
tela-hub jobs regenerate COMPLETED_JOB_ID
~~~

### Kyoto example and shutdown

Run `tela-hub call batches.kyoto '{"machine":"local"}'` from a Hub backed by a full checkout to import the three example files and create an editable draft. See [sample instructions](samples/README.md).

The `usage_count` in `assets list` and the entries in `assets usage ID` count each job with available output once, excluding deleted groups and missing or removed media.

Only on explicit user request, run `tela-hub call hub.shutdown '{"confirm":true}'`. This stops dispatch, cancels queued jobs and requests cancellation on active workers. It preserves drafts, history and finished media. Unconfirmed cancellations remain reserved after 45 seconds and reconcile at next startup. Older ComfyUI servers without per-job cancellation may finish the submitted prompt. Use `tela-hub status` to check offline state. Ordinary commands start Hub again.

### Optional VLM dispatch

New installations have VLM disabled. Follow [setup](MAINTENANCE.md#vlm), enable `vlm_enabled` and run `tela-hub machines check ID` after each configuration change. Check `ok` for ordinary rendering and `vlm_ready` for enhancement or captions. If unavailable use a manual or template prompt, skip automatic enhancement or choose a ready VLM host.
