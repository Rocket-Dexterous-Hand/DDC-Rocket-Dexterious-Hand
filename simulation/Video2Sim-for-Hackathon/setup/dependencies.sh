#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/config.sh"

clone_repo() {
  local url="https://github.com/$1.git" dest="$2"
  if [[ -e "$dest/.git" ]]; then
    echo "Using existing checkout: $dest"
  else
    mkdir -p "$(dirname "$dest")"
    git clone --recursive "$url" "$dest"
  fi
}
repos() {
  clone_repo InternRobotics/InternScenes "$INTERNSCENES_DIR"
  clone_repo PKU-VCL-3DV/SLAM3R "$SLAM3R_DIR"
  clone_repo manycore-research/SpatialLM "$SPATIALLM_DIR"
  clone_repo facebookresearch/sam3 "$SAM3_DIR"
  clone_repo facebookresearch/sam-3d-objects "$SAM3D_DIR"
}
sam3_weights() {
  hf download facebook/sam3 sam3.pt --local-dir "$(dirname "$SAM3_CHECKPOINT")"
}
models() {
  hf download siyan824/slam3r_i2p --cache-dir "$SLAM_HUB_CACHE"
  hf download siyan824/slam3r_l2w --cache-dir "$SLAM_HUB_CACHE"
  hf download manycore-research/SpatialLM1.1-Qwen-0.5B --local-dir "$SPATIAL_MODEL"
  sam3_weights
  hf download facebook/sam-3d-objects --include 'checkpoints/*' --local-dir "$(dirname "$(dirname "$SAM3D_CHECKPOINT")")"
  for file in "$SAM3_CHECKPOINT" "$SAM3D_CHECKPOINT"; do
    [[ -s "$file" ]] || { echo "Missing checkpoint: $file" >&2; return 1; }
  done
}
case "${1:-}" in
  sam3) clone_repo facebookresearch/sam3 "$SAM3_DIR"; sam3_weights;;
  repos) repos;;
  models) models;;
  all) repos; models;;
  paths)
    for key in INTERNSCENES_DIR SLAM3R_DIR SPATIALLM_DIR SAM3_DIR SAM3D_DIR SLAM_HUB_CACHE SPATIAL_MODEL SAM3_CHECKPOINT SAM3D_CHECKPOINT TRAJECTORY_PYTHON SLAM_PYTHON SPATIAL_PYTHON SAM_PYTHON SAM3D_PYTHON ISAAC_PYTHON; do
      printf '%s=%s\n' "$key" "${!key:-<unset>}"
    done;;
  *) echo "Usage: bash setup/dependencies.sh {repos|models|sam3|all|paths}" >&2; exit 2;;
esac
