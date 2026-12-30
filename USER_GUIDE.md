**[English](USER_GUIDE.md)** | [繁體中文](USER_GUIDE.zh-TW.md)

# Tela Hub user guide

## Tela 0.6.1 continuity

New Long Video tasks on Tela 0.6.1 or later default to **Latent chain** for sequential H3 renders and one continuous decode. Select **Native windows** under Long video method to switch back. Use numbered `[Chunk N]` headings or an approximate count, then review the actual timeline. Each segment increments the seed. Generated audio uses 39 overlap frames by default and silent video uses 22. Locked soundtracks are unavailable in this mode.

In Stories, select prompts in order, choose a target workflow and click **Import to Create task**. Edit the imported positive prompts and select the shared assets in Create task. Three prompts with two characters in Multi-Reference make three independent jobs in one draft, each with both characters. Long Video can render each prompt separately or **Chain into one video** with individual segment durations. Native windows use the mean duration. Enable **Keep a reusable latent** to download or import the merged file from each result. Select a saved latent to continue a Long Video. The output includes the preceding 39 frames at native dimensions, which can include padding cropped from the MP4. Merge with overlap 39 to remove that duplicate interval.

Checked and dropped assets appear together above the pickers. Use × to deselect a single item. Usage counts include each successful generation once per asset, even when the batch history or output is removed. Result links show only available media. Saving machine settings, installing models and installing or updating Tela automatically checks the engine and any enabled VLM.

Extend defaults to the head of a video and the tail of a latent. Override the side if needed. Prefix noise ranges from 0 to 0.5 for locked anchors or pin/warmup windows. Latent Decode accepts ordered completed H3 files with matching size and audio presence. Select MP4, PNG for one still, or CPU stitching to safetensors. Specify exact overlaps if automatic detection fails. Separate segment files can be large and remain in the worker job directory for verified retries until history cleanup.

For H3 image, image editing, multi-reference, reference or talking video, choose H3 Latent BF16 or FP16 under **Two-stage latent upscale**. Both use 2× scaling and 0.3 denoise. The MP limit applies to the finished output. With 1.2 MP, 9:16 and 2×, stage one renders 416×736, stage two targets 832×1440 and the final crop yields 810×1440. Videos also offer TaoMate-RefVSR with its companion LoRA. Use **Check and install models** on the worker to get the weights. Custom mode accepts a worker path with optional modifiers such as `model.safetensors:6+2:x2`. Explicit target dimensions must be multiples of 32 within the MP limit. Disable latent export and Spectral Tracing.


On Windows, double-click `G:\tela\tela_hub\tela_hub.bat`, or run in PowerShell:

```powershell
cd G:\tela\tela_hub
.\tela_hub.bat
```

This opens <http://127.0.0.1:8765>. Hub is a local HTML application with a backend;
use the launcher rather than opening index.html directly. Closing the browser does
not stop work. The backend requires Python 3.11+ and uses the Python standard
library, SQLite and native JavaScript. It needs no npm, Node, Flask, PyTorch or
persistent model service. VLM and Tela load only in external worker processes
when their tasks run.

Use **繁中 / English** at the top right to change the UI language. The browser
remembers your choice. Switching preserves selected images, unsent settings and
handwritten prompts. Filenames, task names, prompts and logs keep their original text.

See [the CLI and AI agent guide](CLI.md) for complete CLI examples. Run
`tela-hub capabilities` to discover all operations and their arguments.

AI agents can start with [SKILL.md](SKILL.md) for task selection, draft review,
scheduling and result handling.

## Workflow

1. In a fresh installation, configure the local machine in **Machines**. Add SSH
   hosts such as `user@192.168.1.100` as needed. Upgrades preserve existing machine
   records. **Check Tela / VLM** checks native Tela, FFmpeg, Python, VLM runtime and
   GPU connectivity without loading models. Configure SSH keys and known_hosts
   before adding GB10 or other Linux machines.
2. In **Assets & prompts**, upload files or choose **Import existing ref_* folders**
   to scan `tela-windows-works`. Use ref_char for character images, ref_pics for
   people with backgrounds, ref_vids for motion videos and ref_voice for long
   audio. Identical content is deduplicated rather than copied again.
3. Select images and choose **Regenerate prompts for selected images**, select a
   machine with a local VLM, then create and enqueue the draft. **Fill all missing
   prompts** scans every character and scene image: character images need a
   character description; scene images need character and scene descriptions.
   Only empty fields are filled; existing manual text is preserved. Descriptions
   can also be edited directly. A batch loads the VLM once. If a manual edit occurs
   during regeneration, that edit takes priority; the VLM output remains available
   as a proposal to review, edit and apply.
4. **Create task** includes the upstream's twelve showcase sections and two VLM
   tasks, with brief explanations in the mode menu. Motion control, Character Swap
   and Lip Sync expand every image × source combination; VLM handles multiple
   images in one batch. Other native modes generally combine references into one
   job, numbered by selection order. FL2VA / pi expand first frames × last frames;
   I2V + Audio / Talking Head also generate separately for each image × audio pair.
   Masks, RefMods, shots and model settings appear only where applicable. See
   [the feature catalog and JSON examples](FEATURES.md).
5. Choose **Create draft & review settings**. Each output lists its images, source,
   resolution, seed and final prompt. Prompts are free-form; the six-section format
   is optional. Edit individual jobs, then **Enqueue**. Queued jobs remain editable
   until dispatch; dispatch freezes their settings. Random seeds are drawn when
   the draft is created and remain the same after restarts, retries and segment
   recovery.
6. Each machine runs one group at a time, with its videos processed sequentially.
   Different machines can run in parallel. Move waiting groups up or down, remove
   groups, or pause dispatch. Pause lets the current video finish before stopping
   further dispatch. Removing an active group requests cancellation of its owned
   process tree.
7. Play or download finished outputs. Motion / Swap also produce side-by-side
   comparisons: source on the left, result on the right. Each frame is scaled to
   50% width and height, with aspect-preserving padding. The combined video is
   approximately the result's original width and half its height. It uses the
   result's audio and single-threaded CPU encoding. The original output retains
   its full dimensions.

## Resolution, poses and prompts

- The three segmented video modes default to a **1.2 MP pixel cap and 9:16 portrait**.
  Other ratios include 16:9, 1:1, 3:4, 4:3, 2:3, 3:2, 21:9 and original. Original
  uses the source video ratio, or the character image ratio for Lip Sync. The MP
  cap supports 0.1–16. Dimensions are aligned for the model, kept below the cap,
  then cropped to the chosen ratio without stretching. The default native size is
  832×1440 and the final size is 810×1440, approximately 1.17 MP. Drafts list actual
  dimensions and MP.
- Reference image encoding uses `0.92mp`; motion video encoding uses `0.28mp`.
  These budgets are separate from output resolution. Existing drafts and
  dispatched jobs retain their recorded dimensions.
- **Segment core length** defaults to 10 seconds. **Segment overlap** defaults to
  **3 seconds**, corresponding to 1.5 seconds of context on each side. Context is
  trimmed when joining; it neither extends the final video nor creates a
  crossfade. Native frame alignment may increase the context actually read.
  long_render handles frame alignment, segment continuation, original audio and
  final joining.
- Motion's default `retention_analysis` emphasizes matching `<Video 1>` from the
  first frame onward: body and limb pose, head direction, gaze, facial performance,
  timing and camera viewpoint. `<Picture 1>` supplies identity, outfit, species,
  style and environment. This guidance cannot guarantee that the model will
  overcome large differences in pose or body shape.
- **Source performer** can identify a particular person, for example
  `the woman in the center of <Video 1>`. Refine each final prompt in the draft.
- Asset description changes affect new drafts only. Existing drafts keep their
  complete prompts and are not rewritten by later VLM results or sidecar edits.

## Disconnections, restarts and storage

Enable **Resume automatically at Windows login** in the lower left, or use the
CLI below. After a Windows restart, signing in to the **same account** starts the
scheduler invisibly; reopening the browser is unnecessary. This is a login startup
entry, not a Windows service that runs before login.

Remote agents run independently of SSH and the browser. After restarting, Hub
queries the same job ID. Losing SSH does not free the machine slot or cause a
second dispatch. After the target machine restarts, Hub confirms the old process
is gone before continuing the job. The original long_render manifest verifies
and reuses completed segments. Choose **Resume / retry** for failed work.

**Resume stays on the original machine, directory, models and tool version.**
Hub preserves the helper bundle for each job. Deploying newer helpers does not
overwrite old jobs' tools. Create a new draft to change resolution, prompts,
presets or models. If a renderer publishes an MP4 before recording completion and
all segments are committed, Hub preserves that MP4 as
`output.uncommitted.<id>.mp4`, then lets the original renderer verify inputs and
segments and join them again. Incomplete or changed segments are preserved and
reported as errors, never silently deleted. Linux child processes left by an
agent-only crash continue occupying the slot until confirmed stopped or cancelled.

By default, Hub waits for existing GPU work to finish, using GPU utilization ≤20%
as its start threshold. The GPU lock also coordinates with the original 01–05
scripts. If an idle ComfyUI still holds substantial GPU memory, release its models;
the VLM worker also applies its own memory checks.

In this checkout, local data lives in `G:\tela\tela_hub\hub_data`:

| Path | Contents |
|---|---|
| `hub.sqlite3` | Machines, asset description revisions, drafts, queue, status and API token |
| `blobs` | SHA-256-deduplicated asset copies |
| `bundles` | Frozen Python helper versions for individual jobs |
| `logs/<job-id>.log` | Collected execution log, including native Tela segment logs |
| `results/<job-id>.<ext>`, `results/<job-id>_compare.mp4` | Flat final outputs and comparison videos |
| `server.log`, `bootstrap.log` | Scheduler and startup errors |

The target machine's `<working directory>/.hub` stores remote asset caches,
frozen helper bundles, job state and segments. Interrupting active work preserves
an **Interrupted** history and any partial final results. Clearing completed
history removes logs and intermediates while keeping final outputs in results.
These files can be large; plan backups and disk space. Do not clean `.hub` or
hub_data while their jobs are active.

Hub stores descriptions in SQLite. On import it reads existing `.description.txt`
and `.scene.txt` sidecars, then uses its database as the source of truth. Original
images, legacy sidecars and old outputs are not modified. Old BAT / SH scripts
still read their sidecars; use the Hub UI or CLI to render with Hub-edited descriptions.

## CLI: every UI operation is callable

```powershell
# Start the background scheduler without opening a browser; inspect status
.\tela_hub.bat start
.\tela_hub.bat status
.\tela_hub.bat machines list
.\tela_hub.bat machines check gb10
.\tela_hub.bat machines pause gb10
.\tela_hub.bat machines pause gb10 --resume

# Windows login startup: enable / disable / status
.\tela_hub.bat autostart enable

# Import/list assets; read their IDs and revisions
.\tela_hub.bat assets scan
.\tela_hub.bat assets import 'G:\assets\new-image.png' --category ref_pics
.\tela_hub.bat assets list
.\tela_hub.bat assets get ASSET_ID
.\tela_hub.bat assets edit ASSET_ID --revision 1 --description-file .\character.txt --scene-file .\scene.txt
.\tela_hub.bat assets fill-prompts --machine gb10

# Create a draft from JSON, inspect/edit individual prompts, then enqueue
.\tela_hub.bat batches plan --file .\plan.json
.\tela_hub.bat batches get BATCH_ID
.\tela_hub.bat jobs edit JOB_ID --revision 1 --prompt-file .\final-prompt.txt --seed 42
.\tela_hub.bat batches enqueue BATCH_ID
.\tela_hub.bat jobs logs JOB_ID --follow
.\tela_hub.bat jobs results JOB_ID
.\tela_hub.bat jobs retry JOB_ID
.\tela_hub.bat batches reorder BATCH_ID_2 BATCH_ID_1
.\tela_hub.bat batches cancel BATCH_ID
.\tela_hub.bat batches delete BATCH_ID
```

Example `plan.json` (obtain IDs from assets list):

```json
{
  "name": "Motion tests 2 × 5",
  "kind": "motion",
  "machine": "gb10",
  "images": ["IMAGE_ID_1", "IMAGE_ID_2"],
  "sources": ["VIDEO_ID_1", "VIDEO_ID_2", "VIDEO_ID_3", "VIDEO_ID_4", "VIDEO_ID_5"],
  "megapixels": 1.2,
  "aspect_ratio": "9:16",
  "seed": null,
  "chunk_seconds": 10,
  "overlap_seconds": 3,
  "pose_priority": true,
  "performer": "the main performer in <Video 1>"
}
```

`seed: null` means independent random seeds; an integer fixes the seed. Swap uses
`kind: "swap"` and ref_char `images`; set `aspect_ratio: "original"` to keep the
source video ratio. Lip uses `kind: "lip"`, ref_pics `images` and ref_voice
`sources`. VLM uses `kind: "character_prompt"` or `"motion_prompt"` and `images`,
without `sources`; optional settings include `cpu: true` and `missing_only: true`.
Legacy `size` / `context_seconds` remain supported, but must not be combined with
MP / aspect-ratio fields or overlap fields, respectively.

The full JSON API is also available through the CLI:

```powershell
.\tela_hub.bat call machines.list
.\tela_hub.bat call catalog
.\tela_hub.bat call assets.list '{"category":"ref_pics"}'
.\tela_hub.bat call batches.plan '@plan.json'
.\tela_hub.bat machines save --file .\machine.json
```

The API endpoint is `POST /api/call`, with
`{"op":"batches.plan","args":{...}}`. It shares `service.py` with the CLI and
does not start a second scheduler. Normal output is JSON; failures exit 1 and
write JSON errors to stderr. `logs --follow` streams text; Ctrl+C stops viewing only.

Operations include `capabilities`, `catalog`, `state`, `machines.list/save/check/pause`,
`assets.list/get/import/scan/edit/rename/delete/plan_missing_prompts`,
`batches.list/plan/get/enqueue/reorder/cancel/delete/clear_completed`,
`jobs.get/edit/retry/logs/results/import_result/import_refmod`,
`maintenance.prepare/enqueue`, `models.check` and `autostart`.
`assets.plan_missing_prompts` accepts a machine and optional cpu flag, returning
missing-prompt drafts grouped by character / scene category. Pass the current
revision when editing, renaming or deleting an asset, or editing a job, to prevent
overwriting another edit. `batches.reorder` requires the complete order of all
visible batch IDs. An active group keeps priority until its group finishes.

**Machines** provides **Install Tela**, **Update Tela**, **Check & install models**
and **Update Tela Hub**. Inspect the exact version or model list, then confirm to
queue the operation directly, without creating a draft. Model weights are separate
from the package; missing specialized models are reported explicitly. See
[installation, maintenance and storage](MAINTENANCE.md) for updates, ARM64 source
builds and remote cleanup rules.

Remote generated files live in the machine's configured `<root>/.hub/jobs/<job-id>/`.
After the UI reports success and the local `hub_data/results/<job-id>.<ext>` final
file has been downloaded, that completed job's remote copy can be deleted.
Preserve active jobs, shared `.hub/blobs`, `.hub/bin` and the local database.

HTTP binds only to 127.0.0.1. Writes require `X-Hub-Token`; local programs running
as the same user can retrieve it from `GET /api/bootstrap`. Do not reverse-proxy
Hub to the public internet. Video supports HEAD / Range, so viewing does not load
the whole file into memory. The browser does not autoplay; background tabs pause polling.

Put global data-directory / port flags before the subcommand:

```powershell
tela-hub --data G:\my_hub_data --port 8766 open
```

## Validation coverage

Version 0.8.0 has 167 CPU / integration tests, with two conditionally skipped in
the local environment. They cover queueing, disconnections, recovery, HTTP access
and Range, hidden processes, prompt revisions, task-specific media and parameter
contracts, direct maintenance queueing and duplicate confirmation, pinned-version
installation, parallel CUDA versions, resumable downloads, verification and
conflict preservation. Wheels are also installed and checked outside the checkout.

Browser validation covers all 23 generation forms, media panels, video / audio
playback, omission of hidden fields, per-shot storyboard edits and direct
maintenance queueing after confirmation. The 390px mobile layout has no horizontal
overflow or console errors. The UI shows actual assets, execution state and progress.

GPU testing has used RTX 5090 and GB10, Tela 0.5.19 and existing assets, including
new native modes, native long video, specialized models and image / video
upscaling. Test resolutions and durations vary; Hub retains individual outputs,
dimensions, frame counts, elapsed time and logs. Short-clip timings should not be
treated as 1.2 MP long-video performance. Existing work keeps its original runtime
and frozen bundle.

## Task fields and previews

- Only Motion / Swap / Lip show segment length and overlap controls.
- H3 Image shows images, resolution, seed and prompts; no video, audio or duration.
- FL2VA / pi use first/last-frame galleries. Viggle requires one motion video and
  character / fixed-frame images.
- Inpainting accepts multiple canvases and a keyword or manual mask. FaceFix
  pairs identity images with target videos and uses an automatic or manual mask. Video
  duration follows the source. Canvas and mask share crop / padding transforms;
  outputs use the chosen MP cap and ratio. Legacy CLI still-image Canvas inputs
  remain supported; audio is hidden for still images.
- RefMod Build shows baking references and settings only. Upscale processes each selected
  image and video separately, preserving the source frame rate and audio.
- Multi-reference modes label image, video and audio inputs as optional. Selection
  order is preserved. Video opens in a player; audio plays directly. Previewing
  does not select an asset or autoplay it.

## Model checks and direct maintenance queueing

**Machines → Check & install models** lists installed weights, files available to
copy from that machine's ComfyUI, downloads and disk space. Confirmation queues the
operation directly; each machine still runs one group at a time. Downloads use
pinned official revisions, SHA-256 verification and resumable temporary files.
Existing conflicting files are preserved. Successful installation affects future
jobs' model settings only.

The generic installation catalog is separate from each machine's actual generation
policy. This project's configured local and GB10 machines use `model_policy` to
use the Sulphur video model and a shared INT8 Video VAE for encoding and decoding.
Viggle still needs specialized weights; pi-H3 / AnyFlow keep their required adapters.
See **This project's Sulphur / INT8 model configuration** below.

CLI and UI use the same flow:

```powershell
.\tela_hub.bat call models.check '{"machine":"local"}'
.\tela_hub.bat call maintenance.prepare '{"kind":"install_tela","machine":"local","options":{"version":"latest","cuda":"cu128"}}'
# Review the returned exact version / list, then enqueue using its id:
.\tela_hub.bat call maintenance.enqueue '{"id":"INSPECTION_ID"}'
```

## Free-form prompts, first/last-frame batches and RefMods

- First and last frames have separate multi-select galleries. Two first frames ×
  three last frames create six jobs. With only one side selected, each image
  generates separately. FL2VA needs at least one endpoint; pi can omit both.
  Each pairing and seed is frozen in the draft.
- Generation and storyboard prompts can use natural language without six section
  headings. Empty prompts and invalid asset references are still checked. Edit or
  reapply templates as needed. `{{character}}` and `{{scene}}` resolve to each
  image's descriptions when its draft is created; later description edits do not
  change existing drafts.
- RefMod Build accepts a name and automatically adds successful results to
  **Assets & prompts → RefMod references** after collection. Older results can be
  named and added to the library, where names remain editable. Select them in
  RefMod Render. The library keeps an independent copy after history is cleared.
- Source-video previews are capped at 720px high and constrained by the viewport.
  Click outside the preview dialog to close it and stop playback.

| Mode | Best suited to | Audio |
|---|---|---|
| Lip Sync | An image and existing long audio, generated in segments and joined | Uses the selected audio |
| Talking Head | A person speaking to camera; can generate speech from dialogue text | Generate dialogue or lock existing audio |
| I2V + Audio | General image animation, including action sounds and ambience | Generate audio or lock existing audio |

The latter two are native generation templates rather than separate models.
Talking Head starts without sample lines. For generated speech, supply the speaker
and words, e.g. `(S1) <d>[English] Welcome home.</d>`. Voice samples guide timbre
in generation mode. Lock audio to preserve the original track.
None of these three UI modes offers **No audio**. I2V audio generation is useful
for ambience and effects; lock audio when you already have a complete voice track.

CLI and UI share the same operations:

```powershell
tela-hub jobs import-refmod JOB_ID --name "Red coat character"
tela-hub assets rename ASSET_ID --revision 1 --name "Red coat character v2"
```

The first/last-frame CLI batch options are `options.first_frame_ids` and
`options.last_frame_ids` (asset ID arrays). Legacy single-image `first_frame_id` /
`last_frame_id` remain available; use only one format per side.

## Library imports, elapsed time and drag-and-drop (0.4)

- Finished outputs and job records show elapsed seconds. New jobs measure actual
  execution time, including SAM3 preprocessing, generation and comparison, but
  excluding queue wait. Resumed execution time accumulates. Historical jobs use
  actual process timestamps where available; other values are explicitly marked
  as estimates and may include waiting.
- In **Assets & prompts**, choose a category and drop multiple files onto the page.
  The import button remains available. The drop area shows import progress.
- **Name & add to library** supports finished images, video, audio and RefMods.
  Images can be classified as scene / person images, character images or masks.
  The library keeps independent copies after task history is cleared; original
  files in results keep their filenames. Identical content in the same category
  reuses the existing asset record.

```powershell
tela-hub jobs import-result JOB_ID --name "New scene" --category ref_pics
tela-hub jobs import-result JOB_ID --name "Example clip" --category ref_vids
tela-hub jobs get JOB_ID
```

## Automatic SAM3.1 FaceFix

1. Select FaceFix, choose **Face references**, then select one or more
   **Videos to repair**. Preview assets before selecting them if needed.
2. **Face mask source** defaults to SAM3.1. Use `face`, or identify a target in a
   multi-person scene with text such as `face of the woman`. Adjust the confidence
   threshold or switch to a manual mask as needed.
3. The worker uses the target machine's ComfyUI Python to load
   `sam3.1_multiplex_fp16.safetensors`, detect and track the face, and generate the
   mask. That process exits before Tela performs local repair.

The implementation follows the supplied ComfyUI workflow:
`SAM3_VideoTrack → SAM3_TrackToMask → mask shrink / grow → FaceFix crop repair`.
Shot changes reset tracking. Tracking runs in chunks of at most 120 frames by
default (`mask_chunk_frames` in advanced JSON), carrying the previous chunk's last
mask forward rather than loading the entire video into RAM. SAM input's long edge
is capped at 640, then masks are restored to the generation Canvas dimensions and
frame rate. If no face is detected, the job stops with a log instead of using a
full-frame mask.

ComfyUI needs the core `SAM3_VideoTrack` and `SAM3_TrackToMask` nodes, plus PyTorch,
PyAV, NumPy and OpenCV. Install weights through **Check & install models**. Hub
itself still uses only the Python standard library and does not load GPU models.

Advanced settings include `auto_mask: "sam3"`, `mask_prompt`, `sam3_threshold`,
`mask_grow` (default 16), `mask_shrink` (default 12) and `mask_chunk_frames`.
Manual mode specifies `mask_id` and must not also request automatic masking.

## This project's Sulphur / INT8 model configuration

With the local and GB10 machines' `model_policy`, standard MiniMax-H3 video jobs use
`Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors`.
The policy applies to FL2VA, Ref2VA, FaceFix, storyboards, AnyFlow
and pi-H3. There is no automatic fallback to an NVFP4 main model and no extra
LightX2V / Turbo Fusion LoRA. The configured Heretic text encoder remains in use.

Video VAE encoding and decoding share
`minimax_h3_video_vae_int8_convrot.safetensors`, with INT8 computation explicitly
selected. This also applies to RefMod visual encoding. Viggle Remake uses a
separate architecture and still requires its specialized checkpoint, as explained
in the UI; its Video VAE is also INT8. Required pi-H3 and AnyFlow adapters remain enabled.

Machine model settings apply to newly created jobs. Existing jobs retain their
recorded settings; create a new draft to use a new model configuration. Updating
does not overwrite running jobs, presets, weights or frozen worker bundles.

## Character Designer and draft settings

H3 Image · Character Designer accepts one character and up to three part references. Choose a view preset or six expressions and click any panel to edit its prompt. The optional guide is drawn by Hub. The MiniMax H3 Image compiler is adapted from [H3 Character Sheet Designer](https://github.com/ukr8b3g-cmyk/H3-Character-Sheet-Designer). See the [notice](tools/tela_hub/character_sheet/NOTICE.md).

Machine settings include a VRAM budget for future drafts. Leave it empty for automatic allocation. FaceFix Pro defaults to a 200 px face height limit with VOSR2 enabled. Disable enhancement if the VOSR2 node is unavailable.

## Drop files directly into a task

Each picker supports file drops and independent sorting by name, newest first, least used, duration or favorites. Missing captions are marked in red and remain selectable. Saving new uploads to the library is optional and enabled by default for caption generation jobs.

Drop files above each picker or use **Choose files**. Mix them with items from the library. Hub keeps input copies for previews, scheduling and retries, even if deselected. Task-only files stay out of the library.

- FaceFix pairs each face image with each video. One face and five videos produce five jobs. Three faces and one video produce three. Omit references to restore the existing face.
- Inpainting creates one job per canvas. For SAM3.1, describe one visible target in English, such as `red shirt`. Use the generation prompt for the desired change, such as `Change the shirt to blue.` If no target is detected, the item stops. Try a lower threshold, another keyword or a manual mask.
- Upscale accepts both images and videos in the same batch, with one output per file.

## Recent results pagination and asset deletion

**Recent results** sorts groups by finish time, newest first, then shows 12 groups per page. Use page numbers or Previous / Next
to view all history. Active tasks and drafts keep their original lists. Page
numbers adjust automatically after history is cleared.

Each asset card has **Delete**. It hides the record from the library while
preserving original files, shared blobs and existing job snapshots. Reimporting
the same file can restore the same asset record. New jobs cannot select deleted
assets. A VLM job still running when an asset is deleted will not add it back automatically.

```powershell
tela-hub assets delete ASSET_ID --revision 1
```

All image, video and manual-mask inputs use thumbnail cards and preview buttons.
FaceFix image inputs are identity references; its video input is the repair target,
which is not duplicated as a guide reference. Inpainting has separate Canvas and
mask galleries. Multiple canvases share a single manual mask or keyword. FL2VA first and last frames remain
independently multi-selectable.


## VRAM and individual job skipping (0.6)

Set a VRAM cap on the draft review page; leave blank for Tela automatic management. Apply it to all undispatched jobs or set individual values in the job editor. Enqueueing also saves an edited group value. This budget excludes SAM3 preprocessing.

Use Skip job or Interrupt job in the item list to continue other jobs while retaining history and partial finals. Undispatched skipped jobs can be restored. The CLI supports the same operations, and external paths can be passed directly for automatic import and planning; see [the CLI guide](CLI.md).


## Plan directly from file paths (0.7)

Pass external images, videos and audio in one invocation, without importing or looking up IDs first:

```powershell
tela-hub batches plan --kind motion --machine gb10 --image "D:\incoming\person.png" --video "D:\incoming\motion.mp4" --prompt "Follow the source motion."
tela-hub batches plan --kind lip --machine local --image "D:\incoming\person.png" --audio "D:\incoming\speech.wav" --prompt "Speak in sync with the supplied audio." --enqueue
```

The default is a draft; `--enqueue` submits it immediately. Repeat file flags for
multiple inputs, and use `--first-frame` / `--last-frame` for endpoints. JSON accepts
a `files` object mixed with existing asset IDs. Inputs must be readable on the Hub
host. Relative JSON paths resolve from the JSON directory; flag paths resolve
from the current directory. See [the CLI guide](CLI.md) for examples, locked audio and options.

## Draft Prompt Enhance (0.8)

1. Open a render draft. Choose **Enhance batch** or **Prompt Enhance** on a single item. Select the VLM host and technique. Optionally describe the goal, props, ending and exact lines. To lock spoken words, use `(S1) <d>[English] Let's walk together.</d>`. The job controls duration.
2. **Start enhancement** queues only VLM work. Each combination is examined independently. The model checks motivation, contacts, sightlines, camera placement and timing before writing an English prompt with original dialogue and on-screen copy. Text-only jobs use the brief. Baked RefMod weights cannot be seen as pictures. Supply an image or describe the character.
3. **Automatically apply successful prompts** is checked by default. Successful suggestions update unchanged draft items, even with the browser closed. Failed, skipped or edited items keep their saved prompts. Open **Suggestion applied** to compare with the original. Uncheck before starting to review and apply manually. Wait for automatic enhancement to finish, then edit if needed and confirm the render queue separately.

Enhancement checks the wording and number of supplied `<d>` blocks. Write intentional repeats in the script. Wordless scenes can have ambient sound. Omit dialogue for silent output. For visible text, specify the object and location. Check the rendered speakers, pauses, cuts and ending for stray speech or captions. Prompt timings are approximate.

| Task | Suggested story techniques |
| --- | --- |
| Narrative videos, keyframes, storyboards | Scene and verbatim dialogue, 15s emotional drama, 18s causal comedy or 20s close interaction. Street interviews, product demos, fixed-frame reveals and matching actions are also available |
| Motion and replacement | Weight transfer, prop and hand continuity, identity and lighting |
| Speech and lip sync | Breathing, interview reactions, close interaction |
| Inpainting and FaceFix | Local texture restoration, identity and lighting inside the edit |
| H3 Image | Decisive moment, poster and typography, product still life |

First, last and paired frame anchors use I2VA, L2VA and FL2VA. Ordinary references including I2V + Audio use Tela's `--ref` and the six Ref2VA sections. Unconditioned videos use T2VA. H3 Image separates generation and editing. Upscaling, baking, asset description and maintenance tasks have no render prompt to enhance.

General video analysis outside Motion Control samples five points along the video track, excluding any extra audio at the end. If a frame is unavailable, the worker tries earlier timestamps and logs the adjusted time. Add any important fast action to the brief. Audio analysis measures duration and quiet intervals in the first 180 seconds without transcription. Swap and Lip reuse one prompt. Muse-Glimmer-1.5 30B uses a 16K context for asset descriptions and Motion Control and a 64K context for other enhancements. VLM memory is separate from Tela's render budget.

Motion Control describes identity and environment from the still alone. Each kept segment uses start, middle and end samples, sharing boundaries for five samples across two segments. If fewer than two poses are recognizable, the cue defers to the guide. Fast actions may be missed. The draft line [Motion 2 @72-144] applies to frames 72 through 143 at 24 fps. Only the matching cue reaches each render. Picture and gesture observations are cached separately in .hub/enhance-cache on the VLM host. Matching cache hits skip visual inference, story planning and final rewriting.

Continue motion from the previous segment is on by default. The original picture controls appearance and setting. A sharp frame from the previous five kept frames supplies pose context. The requested overlap is split across the seam. With at least five available frames per side, the next lead-in locks the preceding generated frames, rounded to the nearest supported 5, 22, 39, … frames within the previous core. A 1.5 second overlap typically locks 22 frames and 3 seconds locks 39. Zero overlap uses the still tail alone. Each kept frame appears once and audio retains the original clock. Disable continuity for intentional cuts.

Library prompt filling ignores extra JSON note fields while validating every required field. Invalid answers are retried once per picture; a failed picture does not stop the remaining pictures. Completed results are imported even if the batch fails, with existing text and revision protections preserved. The batch retains its failure status and error details. The next **Fill all missing prompts** selects only assets still missing content. Already dispatched workers retain their original code snapshots; create a new fill batch to use a fix.

Writing and inference references include [MiniMax H3](https://github.com/MiniMax-AI/MiniMax-H3/tree/main/skills/h3-prompt-writing) · [MiniMax H3 Image](https://github.com/MiniMax-AI/MiniMax-H3-Image/tree/main/skills/h3-image-prompt-writing) · [T8 Creative DNA](https://github.com/T8mars/minimax-h3-prompt-skill-T8) · [ComfyUI-llama-cpp VLM](https://github.com/LBK888/ComfyUI-llama-cpp_vlm)


## Media browsing and H3 image editing

Video thumbnails in task creation, Gallery and the asset library play with sound on mouse hover and pause on exit. Browser autoplay policy may require clicking a thumbnail first. Click library or Gallery thumbnails to inspect media at its aspect ratio, capped at 80% of viewport height. In the viewer, Left/Right switches items, Up/Down scrolls, Space toggles video playback, and Delete requests deletion with confirmation. Editing fields keep their normal keys. Gallery Regenerate creates an editable draft with a fresh seed before submission.

Switching tasks keeps selected media and edited prompts. Gray items are incompatible or over the limit and are excluded from the draft. Switch back to use them again or click × to remove them. Other settings are saved separately for each task in this browser. Leaving and re-entering Create task clears media selections.

In Gallery and its preview, **Regenerate** creates a draft with a new seed. **Next task** selects the finished output as a task-only input. Images and videos open in Upscale. Switch to Dub to create one job per selected video with the same audio prompt. **Reopen task** restores the original inputs and settings for that item. The queue version brings back all batch inputs by default.

The face button cycles through 3, 4, 5, 1 and 2 stars. It shares the rating in **Tag**, where **None** clears it. Both rating sorts put unrated items last. **Select all** includes all pages matching the current filters.

In Individual jobs, **Delete result** becomes available when a media job succeeds. After confirmation, the Hub moves the main output to the Windows Recycle Bin and keeps the comparison, sources and job record.

- **H3 Image** generates from text with no reference, or creates a separate job per selected image, with at most one reference per job and the same prompt template.
- **H3 Image (multi-image references)** combines one primary and up to fifteen secondary images in one edit. The primary is `<Picture 1>`; secondary references follow selection order. Click tags to insert them into the prompt. Templates cover person replacement, placing a person in a scene, object replacement, outfits, style transfer and combining people. Candidate count defaults to two with distinct seeds; there is no Cartesian reference batching.
- Both image modes default to **2.0 MP**. The editable starting points follow the [official MiniMax H3 Image prompting guidance](https://github.com/MiniMax-AI/MiniMax-H3-Image#prompting-tips); specify each reference's role and what to preserve.

**Align starting pose** supports individual, selected and all Motion Control drafts. It always uses the original photo and prefers the tenth guide frame, skipping blank frames. The default Ideogram mode uses ViTPose on the worker (models/detection/vitpose-l-wholebody.onnx in ComfyUI, with NumPy, OpenCV and ONNX Runtime in the VLM interpreter). Outline mode uses FFmpeg. H3 uses the raw references and experimental ControlNet uses a short clip. Use a centered single performer.

Optional enhancement runs on aligned images. Automatic queueing requires successful, unchanged items. A subset moves to a separate batch. Visual accuracy still needs review.

**LoRA** scans Tela and ComfyUI loras directories on the worker. Choose compatible safetensors, strength and mode. Machine changes clear selections. Avoid stacking redundant distillation weights.


### Reloading an updated Hub

Hub runs in the background. Closing the browser or opening the UI launcher again reuses the existing process. After updating the source, wait for the queue to be idle and use **Restart Hub** in the header, or CLI `call hub.restart_idle`. The idle check protects active work, and the page reloads after the new process starts. HTML, scripts and styles are held at their startup revision so a running backend cannot accidentally serve a newer, incompatible frontend.

## Task settings and batch enhancement

Each picker independently searches names, tags, collections and descriptions. Select visible items leaves hidden selections intact. Upscale offers RelayVSR 2× or 4× with matching weights and VAE, or SeedVR2 3B at 2×, 3× or 4×. Advanced upscaler overrides take priority.

Both H3 Image modes use the image model with automatic image VAE selection. Completed results show a paused preview. Show result and Show comparison start playback.

Enable automatic queuing with auto-apply on a full enhancement batch. Every suggestion must be applied to the expected revision. Changes, failures or skipped items leave the draft for review. Engine updates preserve the previous installation and versions referenced by unfinished work or machines.

## Tela 0.5.25 tasks

Choose the matching model group in machine settings. Obtain [Ideogram access](https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy) and run `hf auth login` on the worker. Keep credentials out of job settings.

Ideogram text rendering defaults to a square canvas and 12 steps. Edit mode uses one primary image and up to 15 ordered references, with two candidates by default. Snapback preserves the original dimensions for localized edits. Turn it off for fusion. ControlNet requires a precomputed edge, depth or pose map or clip. Dub preserves video while creating audio. Extend counts opening frames at 24 fps within total duration. Locked anchors use 5+17k frames for video or 39+51k with audio. Soft anchors accept arbitrary lengths. Compatible single-stage H3 jobs offer Spectral Tracing on or speed. Upscale now includes SeedVR2 7B Sharp.
