# Installation, updates and remote storage

## Program maintenance

Machines has **Install Tela**, **Update Tela**, and **Update Tela Hub** controls.
Each creates an inspectable draft; enqueue it to run on the chosen machine after
its current group. The same operations are available via CLI:

```sh
tela-hub call batches.plan '{"kind":"install_tela","machine":"local","options":{"version":"latest","cuda":"cu128"}}'
tela-hub call batches.plan '{"kind":"update_tela","machine":"gb10","options":{"version":"v0.5.19"}}'
tela-hub call batches.plan '{"kind":"update_hub","machine":"local"}'
```

Use `batches enqueue ID` after reviewing the draft. All operations retain logs.

Tela versions install in `<machine.engine_home>/releases/<version>`; existing
executables are preserved. A successful version/installation check activates the
new executable for newly planned jobs. Already queued/dispatched jobs retain
their recorded executable. Installation failures do not change the machine
profile. Windows/Linux x86_64 use official archives; ARM64/GB10 builds the official
release from source with CMake/Ninja and the installed CUDA toolkit.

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
    output.mp4 / output.png / output.safetensors
    comparison.mp4              # when a video source comparison applies
    output.work/                # segmented-render intermediate files
    status.json, config.json
    run.log, runner.log
  blobs/                        # shared content-addressed input cache
  bin/<bundle-hash>/            # immutable worker code
```

Hub downloads and checksums results to `<hub_data>/results/<job-id>` and full logs
to `<hub_data>/logs/<job-id>.log`. VLM results are committed to SQLite revisions.

After the UI says **Succeeded** and local files are present, remote copies of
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
