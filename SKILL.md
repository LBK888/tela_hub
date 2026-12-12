---
name: tela-hub
description: Operate Tela Hub through its CLI or loopback API to manage reference assets and VLM prompts, plan and schedule local or SSH generation jobs, inspect progress and results, and perform requested maintenance.
---

# Operate Tela Hub

Use Hub's shared queue and Service contract. The HTML UI, CLI and API operate on
one database; do not launch a separate raw Tela render to bypass an active queue.
This skill describes operation, not development of Hub or the upstream engine.

## Connect to the intended Hub

Run `tela-hub` from an installed environment. In a Windows checkout, use
`.\tela_hub.bat` or `.venv\Scripts\tela-hub.exe`; on Linux, use
`.venv/bin/tela-hub`. Resolve the checkout/environment from the user's workspace.

Use the UI's data directory and port. For custom locations, repeat global flags
**before every subcommand**; they are not persistent session settings:

```powershell
tela-hub --data G:\tela\tela_hub\hub_data --port 8765 capabilities
```

The path above is an example, not a required installation location. Do not create
a second empty database merely because an executable is absent from PATH.
`status` reads health without starting Hub; ordinary API commands start the
background Hub if needed. Closing a CLI/browser does not stop submitted work.

## Discover before choosing inputs

Read `capabilities` for operations and argument types, and `catalog` for the
current task definitions. Use stable task keys and asset/machine IDs, never
translated UI labels or guessed filenames. Machine labels and model policies
are installation-specific.

```powershell
tela-hub capabilities
tela-hub machines list
tela-hub assets list --category ref_pics --limit 20
tela-hub batches list --machine MACHINE_ID --newest --limit 12
```

Replace examples' uppercase IDs with returned values. Read further pages when
needed. Inspect `form.fields`, role categories/cardinalities, defaults and prompt
templates. Send only applicable fields. Capability discovery does not establish
that a model is installed or that a GPU is currently available.

For mode-specific request recipes, read [CLI.md](CLI.md) and
[FEATURES.md](FEATURES.md). For installation, updates or cleanup, read
[MAINTENANCE.md](MAINTENANCE.md). [USER_GUIDE.md](USER_GUIDE.md) explains UI behavior.
Traditional Chinese versions use `.zh-TW.md`. These files live beside this entrypoint
in the repository. If only this file was supplied, resolve references under
`https://github.com/LBK888/tela_hub/blob/main/`.

## External files and per-job controls

For external files, prefer direct planning: `batches plan --kind motion
--machine MACHINE_ID --image IMAGE_PATH --video VIDEO_PATH --prompt-file final.txt`.
Use `--audio` for audio; Lip routes it to sources, other applicable modes to voices.
Repeat flags for multiple inputs. Swap/character VLM images automatically become
ref_char. FL2VA/pi use `--first-frame` / `--last-frame`; Inpainting takes repeated `--canvas` flags
and either `--mask` or `--mask-prompt "red shirt"` to track one visible target with SAM3.1.
Use `--task-only` for one-off FaceFix, Inpainting or Upscale inputs. This hides new
inputs from the library while retaining managed copies. FaceFix expands face images
× videos, Inpainting renders per canvas, and Upscale processes each input separately.
Default output is a draft; add `--enqueue` only when execution is requested.

JSON/API uses `files` with images/videos/audio/first_frames/last_frames/canvas/mask.
Existing ID arrays can be mixed with these paths. Flag paths resolve from cwd;
relative JSON paths resolve from the JSON file's directory. Direct HTTP requires
absolute Hub-host paths, not paths existing only on the GPU machine. Imports keep
managed copies without overwriting manual descriptions. Read
`capabilities.external_files` and the direct-path recipes in [CLI.md](CLI.md).
A submission error containing `batch_id` refers to an existing draft/queue entry;
inspect it before replanning. Media/task validation failures may leave reusable
imports but no draft. `assets import` remains useful for explicit library management.

The draft review page and CLI share resource controls. `batches resources ID
--vram-gb 16` changes undispatched jobs only; `--unlimited-vram` selects automatic
management. `jobs edit ID --revision N --vram-gb 12` sets an individual budget;
`batches.plan` accepts top-level `vram_gb` (positive number or null).
Check `vram_budget_supported` in the catalog. This is a Tela generation budget,
not a hard GPU process limit; SAM3 preprocessing is separate.

Use `jobs skip ID --revision N` for an undispatched item, or `jobs cancel ID
--revision N` for a dispatched item. Both leave the remaining group scheduled.
Intentional skips are `cancelled` with `skipped: 1`; do not count them as rendered
outputs. `jobs retry` restores an undispatched skipped item without a renderer RPC.

## Plan the requested outputs

Use UTF-8 JSON files with `batches plan --file request.json` or
`call OP --file request.json` to avoid shell quoting errors. Generic `call OP '@-'`
also accepts stdin. Import paths are on the **Hub host**; Hub sends selected inputs
to remote machines. For other native media references, use `asset:ASSET_ID` as
specified in the CLI guide.

Common routing decisions:

- `motion`: ref_pics `images` × ref_vids `sources`; image supplies identity/scene,
  video supplies performance. Keep `pose_priority` unless the user wants otherwise.
- `swap`: ref_char `images` × ref_vids `sources`; preserve source background/motion.
- `lip`: ref_pics `images` × ref_voice **`sources`**, for full-length segmented speech.
- `reference_video` / `talking_video`: `images` × **`voices`**, with native `seconds`.
  `options.audio: "selected"` locks each track; `generate` synthesizes audio.
- `keyframe_video` / `pi_video`: `options.first_frame_ids` × `last_frame_ids`.
  Do not mix plural and legacy singular options on the same side. FL2VA needs at
  least one endpoint. With only one side selected, generate once per image.
- `multi_reference` combines inputs into one output rather than making every pair.
- `facefix`: one target video in `sources`, optional identity `images`, and
  `options.auto_mask: "sam3"` for automatic tracking. Manual mode also needs `mask_id`.
- `refmod_build` accepts `options.name` and auto-imports the finished RefMod;
  `refmod_render` consumes `options.refmods`, e.g. `["asset:REFMOD_ID"]`.

Keep user-specified models, prompts, audio, dimensions and seeds. Respect enabled
machine `model_policy`; explicit task options do not override that policy.
For image conditioning without descriptions, generate `character_prompt` or
`motion_prompt` drafts on the selected VLM machine, or use an explicit user prompt.
`assets fill-prompts --machine MACHINE_ID` creates missing-field VLM drafts;
inspect and enqueue them as appropriate. Existing manual text is preserved. Prompts are free-form; six H3 sections are not mandatory.

When the user has no geometry preference, use the UI's 1.2 MP / 9:16 default.
`megapixels` is a cap, not an exact WxH; inspect the resulting native/final size.
`aspect_ratio: "original"` preserves source ratio (image ratio for Lip Sync).
Do not combine legacy `size` with MP/aspect settings. Segmented tasks default to
10-second cores and **3 seconds total overlap**, not 3 seconds on each side.
Native image generation has neither duration nor segment controls.
`seed: null` freezes independent random seeds when planning; an integer fixes them.

## Draft Prompt Enhance

When requested, choose a route from catalog task `story_routes`. Run
`batches enhance DRAFT_ID --route auto --brief-file story.txt` (optional repeated
`--job JOB_ID`, optional `--machine VLM_HOST`). This queues VLM work only.
Successful prompts update unchanged draft items by default, even on partial
failure. Poll **original** `batches get DRAFT_ID` for `enhancement.applied`
and verify the saved prompts or storyboard shots before enqueueing. If the user
wants approval first, add `--review-only` to `batches enhance`, then apply approved
items with `batches apply-enhancements DRAFT_ID --job JOB_ID`. Check for stale
results, errors, speaker lines and source roles. Audio timing is measured, not transcribed.

## Review, enqueue and observe

Planning returns a draft batch and its expanded jobs. Verify **job count**, target
machine, selected pairs, resolved prompts, dimensions and seeds before dispatch.
A retry of `batches.plan` creates a new batch: after a timeout, first inspect
`batches list/get` rather than blindly creating duplicates.

```powershell
tela-hub batches plan --file request.json
tela-hub batches get BATCH_ID
tela-hub jobs edit JOB_ID --revision CURRENT_REVISION --prompt-file final.txt --seed 42
tela-hub batches enqueue BATCH_ID
tela-hub jobs get JOB_ID
tela-hub jobs logs JOB_ID --offset 0
tela-hub jobs results JOB_ID
```

Enqueue when generation is within the user's request; if they asked only for a
plan, return the draft IDs without dispatching. Do not add a confirmation step
when the current request already authorizes the operation.

Read the latest revision before editing assets/jobs. A stale revision must be
reloaded rather than forced. Only undispatched draft/queued jobs are editable;
edit storyboard prompts/seeds through `jobs edit --shots-file`, not an outer prompt.
Dispatched jobs keep their frozen machine, config and helper bundle on retry.

Progress is in `remote.progress`; logs return `text` and the next byte `offset`.
`--follow` streams plain text; other commands return JSON. Execution time is
`elapsed_seconds`, with `elapsed_estimated` identifying historical estimates.
Normal completion is `succeeded`; report `failed` or `cancelled` honestly.
On `orphaned`, a missing remote state or a network timeout, inspect ownership and
logs: elapsed time alone does not prove that the worker stopped. Do not free its
slot, delete inputs, or dispatch a duplicate render to work around uncertainty.
Diagnose a failed attempt before retrying; stop repeated retries when no new fix
or evidence is available.

## Deliver results and maintain requested scope

Use `jobs results` for local final paths, including any comparison video. Confirm
files exist before reporting success; partial artifacts are not full batch success.
Finals are flat under `results/ID.ext` and `results/ID_compare.mp4`. Use
`jobs import-result JOB_ID --name NAME [--category CATEGORY]` when the user wants
an independently reusable library copy. Report batch/job IDs, output paths,
status and elapsed seconds, in the user's language.

`batches cancel` interrupts work but keeps history/partial finals. Clearing terminal
history removes logs/intermediates and resume data, retaining final outputs.
Asset deletion hides future selection while keeping frozen inputs. Apply these
operations only within requested cleanup/cancellation scope; do not clean an
unrelated queue or shared remote caches.

For authorized installation/update/model work, inspect with `maintenance prepare`
or `models check`, review the returned exact version/models, then
`maintenance enqueue PREVIEW_ID`. Previews expire after 12 hours or machine changes;
reusing a valid preview is idempotent. Maintenance joins the machine queue, has no
prompt draft, and preserves existing workers. Do not replace active binaries or
edit SQLite, presets or frozen job configs to bypass the API.

Failures return `{"error":"message"}` on stderr with exit 1; Ctrl+C exits 130.
For HTTP integrations, use the loopback `/api/bootstrap` token in `X-Hub-Token`
with `POST /api/call`. Keep tokens out of logs and published artifacts.
