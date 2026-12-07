#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
video=$(realpath -e "${1:?Usage: bash pipeline/service_area/run.sh VIDEO EXPERIMENT [SEED]}")
experiment=${2:?Missing experiment name}
[[ $experiment != */* && $experiment != . && $experiment != .. ]] || exit 2
cd "$root"
source setup/config.sh
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export V2S_OUTPUT="$root/result/$experiment"
mkdir -p "$V2S_OUTPUT"
bash pipeline/run.sh "$video" auto "$experiment" --to spatial
folder=pipeline/service_area
PYTHONPATH="${SAM3_LIB:-}${PYTHONPATH:+:$PYTHONPATH}" "$SAM_PYTHON" "$folder/objects.py" "$V2S_OUTPUT"
"$SLAM_PYTHON" "$folder/layout.py" "$V2S_OUTPUT" --seed "${3:-42}"
"$SAM3D_PYTHON" pipeline/generate.py
blender -b -t 6 --python-exit-code 1 -P "$folder/surface.py" -- "$V2S_OUTPUT"
"$SLAM_PYTHON" "$folder/architecture.py" "$V2S_OUTPUT"
blender -b -t 6 --python-exit-code 1 -P "$folder/instances.py" -- "$V2S_OUTPUT"
# Apply the annotated fixture layout only to its original recording.
reference="$root/video/服务区.mp4"
if [[ -f "$reference" ]] && cmp -s "$reference" "$video"; then
  "$SLAM_PYTHON" "$folder/fixture_samples.py" "$V2S_OUTPUT"
  blender -b -t 6 --python-exit-code 1 -P "$folder/fixtures.py" -- "$V2S_OUTPUT"
fi
