#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
vlm_python="${TELA_VLM_PYTHON:-$HOME/python_Comfyui/bin/python}"
comfy_root="${TELA_COMFY_ROOT:-$HOME/ComfyUI}"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
if ! command -v "$vlm_python" >/dev/null 2>&1; then
    printf 'VLM Python not found: %s\nSet TELA_VLM_PYTHON to its full path.\n' "$vlm_python" >&2
    exit 1
fi
exec "$vlm_python" "$script_dir/scripts/vlm_prompts.py" motion --root "$script_dir" --comfy-root "$comfy_root" "$@"
