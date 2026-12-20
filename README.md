**[English](README.md)** | [繁體中文](README.zh-TW.md)

# Tela Hub

A lightweight HTML UI and CLI for scheduling Tela generation on a local Windows
computer and Linux/ARM64 machines over SSH. Python 3.11+, SQLite and native
JavaScript; no web framework or model loaded in the scheduler.

![Tela Hub dashboard](docs/images/tela-hub-dashboard.png)

Use **繁中 / English** at the top right to switch languages. Your choice is saved
locally; selected assets and unsent prompts stay in place.

## Install

```powershell
git clone https://github.com/LBK888/tela_hub.git
cd tela_hub
.\install.bat
.\tela_hub.bat
```

Or `pip install .` then `tela-hub open`; Linux: `./install.sh` then
`.venv/bin/tela-hub open`. Install FFmpeg/FFprobe separately. Configure a native
Tela executable and its model directory in Machines. Hub and Tela have separate
installations; model weights and private assets are never bundled or uploaded.

Open http://127.0.0.1:8765. Closing the browser does not stop generation. Machine
queues, seeds, prompts and logs persist. SSH agents survive connection loss.

Portable layout:

```text
workspace/
  tela/                  # upstream Tela checkout and versioned native runtimes
  tela_hub/              # this repository
    hub_data/            # private database, blobs, logs; flat final files in results/
    tela-windows-works/  # private legacy scripts and references
    my_asset/            # private input materials
    local_config/       # private machine presets
```

An installed wheel stores data in `%LOCALAPPDATA%/TelaHub` or
`~/.local/share/tela-hub`. Override with `TELA_HUB_HOME` or `--data`.

See [the user guide](USER_GUIDE.md), [feature catalog](FEATURES.md), and
[maintenance and remote storage](MAINTENANCE.md). AI agents can start with
[the CLI guide](CLI.md) and `tela-hub capabilities` for a JSON operation manifest. Provide [SKILL.md](SKILL.md) to an AI agent for operational guidance.
All UI operations are also available through `tela-hub call OP JSON` and the authenticated loopback API.

Each generation mode shows only its applicable media and settings. Videos/audio
can be previewed while choosing references. Machines includes version-confirmed
installation/update and model inspection/installation; confirmation queues the
operation directly. Dedicated models are copied locally or downloaded from pinned
official sources, separately from this package.

I2V + Audio and Talking Head create one job per image × audio pair. Each job
uses its own image description when the prompt is left blank, and freezes an
independent random seed (or the chosen fixed seed). With locked audio, multiple
selected tracks are used individually. Multi-Reference still combines its inputs.

FL2VA and pi-H3 use separate thumbnail galleries for first and last frames. Each
gallery supports multiple images and can be cleared independently. Jobs expand
as first frames × last frames; selecting only one end generates one job per image.
Use `options.first_frame_ids` / `options.last_frame_ids` in the CLI. Legacy
`first_frame_id` / `last_frame_id` options remain supported. For batched locked audio, use `options.audio: "selected"`
with `images` and `voices` arrays in `batches.plan`.

## Development

```sh
python -m unittest discover -s tools -p 'test_*.py'
python -m pip wheel --no-deps . -w dist
```

Hub follows this repository’s Apache-2.0 license. Tela is a separately installed upstream project under its
own license; this repository does not redistribute Tela binaries, source, or
weights. Inter font is bundled under its included OFL license.


Draft review supports a VRAM cap (automatic by default), and individual jobs can be skipped or interrupted. CLI users can pass external file paths directly when planning; see [the CLI guide](CLI.md).

Try the [20-second Kyoto Multi-Reference example](samples/README.md) with the included portrait, voice and Blender camera guide.

### Optional prompt enhancement

New installations leave the VLM off. Manual prompts, templates and ordinary rendering work without it. See [optional setup](MAINTENANCE.md#vlm) to enable captioning and enhancement. ComfyUI and vLLM servers are unnecessary.
