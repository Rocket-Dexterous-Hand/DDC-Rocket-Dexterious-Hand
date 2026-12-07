#!/usr/bin/env bash
set -euo pipefail
stages=(frames slam spatial review segment generate localize assemble texture)
usage() {
  echo "Usage: bash pipeline/run.sh VIDEO CAMERA_JSON|auto EXPERIMENT [--from STAGE] [--to STAGE]"
  echo "A name writes to result/NAME in the repository. Explicit directory paths are also supported."
  echo "Stages: ${stages[*]}"
}
if [[ ${1:-} == --help ]]; then usage; exit; fi
if (( $# < 3 )); then usage >&2; exit 2; fi
video=$(realpath -e "$1")
camera=$2
if [[ $camera != auto ]]; then camera=$(realpath -e "$camera"); fi
S=$(cd "$(dirname "$0")" && pwd)
case "$3" in
  */*) run=$3;;
  *) run="$S/../result/${3:?missing experiment name}";;
esac
shift 3
index() {
  for i in "${!stages[@]}"; do
    if [[ ${stages[i]} == "$1" ]]; then echo "$i"; return; fi
  done
  echo "Unknown stage: $1" >&2; return 2
}
first=0
last=$(index texture)
while (( $# )); do
  case "$1" in
    --from) first=$(index "${2:?missing start stage}");;
    --to) last=$(index "${2:?missing end stage}");;
    *) usage >&2; exit 2;;
  esac
  shift 2
done
if (( first > last )); then echo "Stage range is reversed" >&2; exit 2; fi
mkdir -p "$run"
D=$(realpath "$run")
source "$S/../setup/config.sh"
export V2S_OUTPUT="$D" OMP_NUM_THREADS=4
bind_input() {
  if [[ -e "$2" || -L "$2" ]]; then
    [[ "$1" -ef "$2" ]] || { echo "Run directory belongs to another input: $2" >&2; exit 2; }
  else ln -s "$1" "$2"; fi
}
bind_input "$video" "$D/input.mp4"
if [[ $camera == auto ]]; then
  [[ ! -L "$D/camera.json" ]] || { echo "Existing run uses an external camera track" >&2; exit 2; }
else
  bind_input "$camera" "$D/camera.json"
fi
need() {
  for file in "$@"; do
    [[ -s "$D/$file" ]] || { echo "Stage $stage requires $D/$file" >&2; exit 1; }
  done
}
for stage in "${stages[@]:first:last-first+1}"; do
  echo "Running $stage"
  case "$stage" in
    frames)
      mkdir -p "$D/frames"
      ffmpeg -nostdin -v error -y -i "$video" -vf 'select=not(mod(n\,3))' -vsync vfr -start_number 0 "$D/frames/%04d.jpg";;
    slam)
      need frames/0000.jpg
      HF_HUB_CACHE="$SLAM_HUB_CACHE" "$SLAM_PYTHON" "$SLAM3R_DIR/recon.py" --img_dir "$D/frames" --save_dir "$D/results" --test_name scene --gpu_id 0 --keyframe_stride 2 --initial_winsize 5 --win_r 4 --num_points_save 300000 --save_preds
      if [[ $camera == auto ]]; then
        "$SLAM_PYTHON" "$S/video_camera.py" "$D"
        camera="$D/camera.json"
      fi
      "$SLAM_PYTHON" "$S/align_slam_cloud.py" "$D/results/scene/preds" "$camera" "$D/cloud.ply";;
    spatial)
      need cloud.ply
      export PYTHONPATH="$SPATIALLM_DIR${PYTHONPATH:+:$PYTHONPATH}"
      "$SPATIAL_PYTHON" "$SPATIALLM_DIR/inference.py" --point_cloud "$D/cloud.ply" --output "$D/layout.txt" --model_path "$SPATIAL_MODEL" --code_template_file "$SPATIALLM_DIR/code_template.txt" --detect_type all --seed 42
      "$SPATIAL_PYTHON" "$S/boxes.py";;
    review) need boxes.json cloud.ply; "$SLAM_PYTHON" "$S/review.py";;
    segment) need review.json regions.json; PYTHONPATH="${SAM3_LIB:-}${PYTHONPATH:+:$PYTHONPATH}" "$SAM_PYTHON" "$S/segment.py";;
    generate) need assets_input.json; "$SAM3D_PYTHON" "$S/generate.py";;
    localize) need assets_input.json boxes.json cloud.ply; "$SLAM_PYTHON" "$S/localize.py";;
    assemble) need localized.json boxes.json review.json; blender -b -t 8 --python-exit-code 1 -P "$S/assemble.py";;
    texture)
      need room.blend boxes.json cloud.ply review.json
      source "$S/../setup/config.sh"
export V2S_OUTPUT="$D/textured"
      mkdir -p "$V2S_OUTPUT"
      "$SLAM_PYTHON" "$S/../texturing/sample.py" "$D"
      blender -b -t 8 --python-exit-code 1 -P "$S/../texturing/apply.py" -- "$D/room.blend";;
  esac
done
