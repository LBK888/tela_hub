**[English](MAINTENANCE.md)** | [繁體中文](MAINTENANCE.zh-TW.md)

# Installation, updates and remote storage

See [the user guide](USER_GUIDE.md) for the UI workflow and [the CLI guide](CLI.md)
for complete command examples.

## Program maintenance

Machines has **Install Tela**, **Update Tela**, **Check and Install Models**, and
**Update Tela Hub** controls. Inspect the exact version or model list, then confirm
to add the operation directly to the machine queue. Maintenance has no draft or
prompt editor. It runs after the current group and retains its full log.

The same flow is available via CLI:

```sh
tela-hub call maintenance.prepare '{"kind":"install_tela","machine":"local","options":{"version":"latest","cuda":"cu128"}}'
tela-hub call maintenance.prepare '{"kind":"update_tela","machine":"gb10","options":{"version":"v0.5.19"}}'
tela-hub call models.check '{"machine":"local"}'
tela-hub call maintenance.prepare '{"kind":"update_hub","machine":"local"}'

# Review the returned version/list, then use its id:
tela-hub call maintenance.enqueue '{"id":"INSPECTION_ID"}'
```

An inspection freezes the release/commit, model revision and checksums. It expires
after twelve hours; changed machine settings require another inspection.
Confirming the same inspection twice returns the same queued batch.

Tela versions install in `<machine.engine_home>/releases/<version>/<platform-variant>`; existing
executables are preserved. A successful version/installation check activates the
new executable for newly planned jobs. Already queued/dispatched jobs retain
their recorded executable. Installation failures do not change the machine
profile. Windows/Linux x86_64 use official archives; ARM64/GB10 builds the official
release from source with CMake/Ninja and the installed CUDA toolkit.
The ARM64 source commit is checked against the inspected tag. Different CUDA
archives have separate installation identities; nested executable paths are
recorded for reliable retries. Activation receipts are written atomically.

## Models

Model installation first reuses weights already in the configured Tela directory,
then looks for the same filenames under that machine's ComfyUI models. It copies
existing weights; unavailable dedicated weights download from pinned official
Hugging Face revisions with SHA-256 verification. Large files are streamed through
resumable `.partial` files and published only after verification. Per-file leases
prevent concurrent writers. Conflicting existing files are preserved.

The generic installation catalog includes H3 Image, FL2VA, Ref2VA bases,
Viggle Swap/Edit, pi-H3 DWD and AnyFlow adapters, RelayVSR/SeedVR2 and their VAEs.
Generic candidate selection may depend on GPU capabilities; it is separate from
the machine's actual generation policy. In this project, the configured local and
GB10 machines use `model_policy` to fix standard H3 jobs to Sulphur INT8 and the
same INT8 Video VAE for encoding and decoding, without an NVFP4 main-model
fallback or extra LightX2V. Viggle keeps its dedicated architecture; pi-H3 and
AnyFlow retain required adapters. The custom Heretic text encoder must be
available locally and is not replaced. See [model configuration](FEATURES.md).

The dialog shows installed/copy/download status and required/free space. Select a
subset if desired. CLI accepts `models` IDs in `models.check`. Successful installs
set profiles for future jobs; already frozen jobs retain their original settings.
Inspection checks headers and sizes; installation checks hashes or reuses a receipt
whose file size and modification time still match. Hub remains free of GPU/model
libraries; all copy/download/model work runs in the external worker.

Hub updates require a clean source checkout and fast-forward `origin/main`.
Incoming Python files are compiled before merging; no hard reset or source edits
are discarded. Installed wheel deployments can update from the GitHub package.
Hub restarts its web/scheduler process after successful update; detached workers
continue independently. Back up the SQLite database before major upgrades. Hub
does not automatically downgrade database schemas.

## Where results live

On a target machine:

```text
<machine.root>/.hub/
  jobs/<job-id>/
    output.mp4 / output.png / output.wav / output.safetensors
    comparison.mp4              # when a video source comparison applies
    output.work/                # segmented-render intermediate files
    status.json, config.json
    run.log, runner.log
  blobs/                        # shared content-addressed input cache
  bin/<bundle-hash>/            # immutable worker code
```

Hub downloads and checksums final results directly into `<hub_data>/results/`:
`<job-id>.mp4`, `<job-id>_compare.mp4`, `<job-id>.png`, `<job-id>.wav`, or
`<job-id>.safetensors`. Old per-job result folders migrate automatically, retaining
both copies and reporting a conflict if their contents differ. Logical media URLs
and CLI `jobs results <id>` remain compatible. Full logs live at
`<hub_data>/logs/<job-id>.log`. VLM results are committed to SQLite revisions.

Stopping a running group leaves it in recent results as **Interrupted**. Completed pairs
and committed main videos remain viewable even if comparison creation was stopped.
Stopping does not automatically clear intermediate files needed for an explicit retry.

**Clear completed** / `tela-hub batches clear-completed` requests cleanup of successful
groups only. Failed/interrupted groups have an individual **Clear history** action
(`batches delete <id>`), which also discards their ability to resume. Cleanup first
verifies local final artifacts, confirms all remote processes have exited, then
removes that group's logs and job workspaces. Flat final outputs remain. A durable
cleanup receipt survives restarts; an offline machine or conflicting artifact
leaves the record visible with a retry status. Shared blobs, models and bundles
are retained. Clearing never launches generation or permits retrying a cleared job.

After the UI says **Completed** and local files are present, remote copies of
that completed job may be deleted without losing local playback. This removes
remote segment resume/recovery data. Do not delete running/queued job directories,
shared blobs or active bundles. Deleting only remote files does not delete local
copies; deleting local copies is a separate action.

If remote state disappears during collection, Hub verifies already recovered
copies or reports missing artifacts; it must not silently regenerate a known
completed task. A missing active remote job is reported as a failure and requires
explicit recovery/retry. Preserve the database even if you clear media caches.

## Migrating old partial jobs

Legacy render identities contain absolute paths. Junctions alone cannot preserve
them after physical moves. The one-time migration must back up and verify each
affected manifest and input; it must not alter seeds, prompts or frame schedules.

For a migrated legacy `.work` directory, use the recorded-job entry instead of
creating a new Cartesian batch ID:

```sh
python tools/resume_legacy.py path/to/job.work --dry-run
python tools/resume_legacy.py path/to/job.work
```

This validates fingerprints, native version and the exact frame plan, then uses
the original renderer under the shared GPU lease. It does not relax hash checks.

## VLM

Skip this section for manual prompts and templates. The worker runs llama-cpp-python in a subprocess independently of Tela's encoder. No persistent server is needed.

1. Choose a separate Python environment or reuse ComfyUI Python. Run `python -m pip install Pillow psutil` there. Follow the [JamePeng CUDA releases](https://github.com/JamePeng/llama-cpp-python/releases) for llama-cpp-python. The tested build is 0.3.46 with Qwen35ChatHandler, reasoning_budget, reasoning_start_in_prompt and GPU offload.
2. Download both files (~23.7 GB) from the [pinned model repository](https://huggingface.co/llmfan46/Qwen3.8-27B-Uncensored-Heretic-Native-MTP-Preserved-GGUF/tree/e27227bf3855c461e939f1bfa4a5ff422048152e) to `<ComfyUI root>/models/LLM/Qwen3.8/` on the worker. An equivalent folder tree works without ComfyUI.

   - `Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-Q6_K.gguf`
   - `Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-mmproj-BF16.gguf`

3. Enable VLM in the machine editor, enter the VLM interpreter and ComfyUI root, save and run Check Tela/VLM. Recheck after changes. GPU enhancement needs 26 GiB free VRAM or 28 GiB free shared memory on GB10.
4. Clear the checkbox to disable. Missing VLM dependencies do not fail Tela diagnostics. Use `machines check ID` to verify `vlm_ready` before scheduling. Configure remote hosts separately.

For Multi-Reference camera guides, mark the draft or brief as “3D previs”. Describe target settings separately and wrap each spoken line in its own `<d>…</d>` block.

Choose the JamePeng wheel matching the worker OS, architecture, Python ABI and CUDA. For ARM64 use a compatible build or compile from source. Use the intended worker interpreter and replace the example path with the downloaded wheel. Avoid replacing it with the generic PyPI package.

```sh
python -m pip install Pillow psutil
python -m pip install "/path/to/downloaded/llama_cpp_python.whl"
```
