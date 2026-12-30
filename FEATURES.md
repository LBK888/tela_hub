**[English](FEATURES.md)** | [繁體中文](FEATURES.zh-TW.md)

# Official generation features

Tela 0.6.1 adds latent chains for Long Video with optional prompts from Stories, Latent Decode, tail selection, prefix noise and stage-two Spark warmup. See the [user guide](USER_GUIDE.md).

For request examples and automation, see [the CLI guide](CLI.md). For installation,
updates and storage, see [maintenance](MAINTENANCE.md).

The catalog tracks the twelve numbered sections in the [upstream showcase](https://github.com/sfumato-ai/tela#visual-showcase).
Those sections include generation modes and reusable settings; Hub exposes recipes
for both. Every recipe uses the same queue, frozen seed/prompt, logs and result collection.

| # | Hub entries | Inputs / dedicated weights |
|---|---|---|
| 1 | Motion control, Character Swap | Character/scene image × guide video; existing Ref2VA preset |
| 2 | Multi-Reference | Ordered images, up to 16 videos and 16 voice refs, combined into one output |
| 3 | Native Long Video | Duration, window frames/overlap, average/pin/warmup blend; separate from segmented legacy jobs |
| 4 | H3 Image, I2V + Audio | Standard H3 policy for stills/reference video; generic installs can use dedicated H3-Image weights |
| 5 | Talking Head, pi-H3 DWD, Lip Sync | Exact dialogue or recorded speech; pi requires a compatible base + DWD adapter |
| 6 | FL2VA keyframes | First frames × last frames; Sulphur policy or a compatible FL2VA checkpoint |
| 7 | Reference Cache | `ref_cache: auto/off/dna`; not compatible with native windowing |
| 8 | Viggle Swap, Viggle Edit | Matching dedicated swap/edit checkpoint; pins/knots optional |
| 9 | RefMod Build/Render, Storyboard | Bake `.safetensors` references; apply ordered RefMods or ordered JSON shots |
| 10 | Inpainting, FaceFix | Canvas + grayscale mask; white redraws, black preserves. SAM3.1 tracks a face or a keyword target, with manual masks optional |
| 11 | Flow Samplers | Ten samplers; a sampler list creates comparable jobs with the same seed/inputs |
| 12 | AnyFlow 2.0 | Compatible base + AnyFlow adapter; Euler/CFG1, usually 4 steps |
| Extra | Upscale | RelayVSR or SeedVR2 with its own weights; PNG/MP4 |

The two VLM prompt tasks remain available. The generation menu includes short explanations in both UI languages. Native
multi-reference recipes combine selected references into one ordered bundle.
Motion/Swap/Lip expand images × sources; I2V + Audio/Talking Head expand images ×
audio; FL2VA/pi expand first frames × last frames.
Every task declares its applicable controls and media roles. Still images have no
audio, duration or segmented-render settings. FL2VA/pi use dedicated keyframe
selectors. Canvas edits use the canvas timeline; Canvas and mask share the same cover crop and padding transform before native
editing, so changing the output aspect does not shift the mask. Upscale processes
each selected image or video and preserves its FPS/audio. Media can be previewed before
selection, with no autoplay or eager audio downloads.

## Model configuration

Use **Machines → Check and Install Models** to inspect and install dedicated
weights. This installation uses the supplied Sulphur INT8 model for standard
H3 video and single-frame generation, including first/last-frame conditioning.
Viggle Remake has a different architecture and keeps its dedicated checkpoint.
No additional LightX2V/Turbo Fusion LoRA is stacked on the fused Sulphur model.

Use per-task **Native options** or machine **Model profiles**, for example:

```json
{
  "image": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors", "image_vae": "none"},
  "fl2va": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors"},
  "pi": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors", "dwd_adapter": "pi_h3_1_5_4step_dwd_adapter_int8_convrot.safetensors"},
  "viggle_swap": {"checkpoint": "viggle_remake_swap_pruned_int8_convrot.safetensors"},
  "viggle_edit": {"checkpoint": "viggle_remake_edit_pruned_int8_convrot.safetensors"}
}
```

Explicit model paths may be local to the selected machine. Bare filenames search
that machine's Tela models and ComfyUI models. Missing weights are reported by
name rather than silently using an unrelated checkpoint. Hub does not download
large model weights without a separate explicit action.

Precedence is catalog defaults, then machine profile, then explicit task options.
An enabled machine `model_policy` finally fixes the standard H3 checkpoint and
both Video VAE paths to the selected weights (Sulphur and the same INT8 VAE here);
it removes additional LightX2V/Turbo Fusion adapters. AnyFlow and pi retain their
necessary specialized adapters.
The merged configuration is validated and frozen before dispatch. A locked audio
track is sent exactly once. AnyFlow loads one matching adapter without also
loading the preset copy. Inapplicable parameters fail before dispatch. Storyboard
jobs expose per-shot prompts/seeds for editing rather than an unused outer prompt.

Older Tela 0.5.4 lacks AnyFlow and newer samplers; 0.5.16 supports AnyFlow
but lacks `res_2s` and the new upscalers. Tela 0.5.19 supports the current catalog.
Version checks reject known unsupported combinations before dispatch. Model
presence/compatibility and actual GPU rendering remain separate from CLI support.

## CLI examples

```sh
tela-hub call catalog
tela-hub batches plan --file plan.json
```

`plan.json` for a still:

```json
{"kind":"image","machine":"local","images":["IMAGE_ID"],"megapixels":1.2,"aspect_ratio":"9:16","seed":42,"options":{"image_vae":"none"}}
```

For localized editing:

```json
{"kind":"inpaint","machine":"local","prompt":"Redraw the masked region to match the reference, preserving the surrounding scene.","options":{"canvas_id":"VIDEO_ID","mask_id":"MASK_ID","denoise":1,"mask_feather":16}}
```

For sampler comparison:

```json
{"kind":"flow_sampler","machine":"local","images":["IMAGE_ID"],"seed":42,"options":{"samplers":["euler","er_sde","dpmpp_2m"]}}
```

For storyboards, `options.shots` accepts an array or `{"shots":[...]}`. Use
`asset:ID` (optionally followed by reference sizing) for media. Each shot needs
its own prompt; frames/seconds are mutually exclusive. The adapter omits the
outer CLI prompt and freezes a seed for every shot.

Native recipes retry by rerunning their native operation. Committed, checksummed
outputs can be reused; partial native diffusion has no segment checkpoint.
The older segmented recipes retain frame-level segment resume.

Validation includes task/media contracts, direct maintenance queues, model resume and
checksums, installed-wheel operation and real GPU outputs on an RTX 5090 with Tela
0.5.19. This does not claim equivalent quality across samplers or successful
benchmarking on every machine; GB10 active workloads keep their frozen versions.


## Automatic face masks and output reuse

FaceFix defaults to SAM3.1 automatic face tracking and source audio preservation.
A manual mask remains available. Silent canvases stay silent; still canvases do
not expose audio settings. The SAM3 worker imports the target machine's existing
ComfyUI core nodes in a separate process, releases its GPU memory, then runs Tela.

All committed images, videos, audio and RefMods can be named and copied into the
asset library using `jobs.import_result`. Their archived results stay unchanged.
New job responses include `elapsed_seconds` and `elapsed_estimated`; UI displays
the same fields. Assets can be uploaded through either file selection or drag/drop.


Draft review supports a VRAM cap (automatic by default), and individual jobs can be skipped or interrupted. CLI users can pass external file paths directly when planning; see [the CLI guide](CLI.md).
