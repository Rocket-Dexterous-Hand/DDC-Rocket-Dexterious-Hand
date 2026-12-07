# Source this file from Bash. Optional site-specific settings live in .env.
V2S_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [[ -f "$V2S_ROOT/.env" ]]; then
  case $- in *a*) _v2s_restore_export=false;; *) _v2s_restore_export=true;; esac
  set -a
  source "$V2S_ROOT/.env"
  if [[ $_v2s_restore_export == true ]]; then set +a; fi
  unset _v2s_restore_export
fi
export V2S_UPSTREAM="${V2S_UPSTREAM:-$V2S_ROOT/upstream}"
export V2S_MODELS="${V2S_MODELS:-$V2S_ROOT/models}"
export V2S_ENVS="${V2S_ENVS:-$V2S_ROOT/envs}"

export INTERNSCENES_DIR="${INTERNSCENES_DIR:-$V2S_UPSTREAM/InternScenes}"
export SLAM3R_DIR="${SLAM3R_DIR:-$V2S_UPSTREAM/SLAM3R}"
export SPATIALLM_DIR="${SPATIALLM_DIR:-$V2S_UPSTREAM/SpatialLM}"
export SAM3_DIR="${SAM3_DIR:-$V2S_UPSTREAM/sam3}"
export SAM3D_DIR="${SAM3D_DIR:-$V2S_UPSTREAM/sam-3d-objects}"

export TRAJECTORY_PYTHON="${TRAJECTORY_PYTHON:-$V2S_ENVS/trajectory/bin/python}"
export SLAM_PYTHON="${SLAM_PYTHON:-$V2S_ENVS/slam3r/bin/python}"
export SPATIAL_PYTHON="${SPATIAL_PYTHON:-$V2S_ENVS/spatiallm/bin/python}"
export SAM_PYTHON="${SAM_PYTHON:-$V2S_ENVS/sam3/bin/python}"
export SAM3D_PYTHON="${SAM3D_PYTHON:-$V2S_ENVS/sam3d/bin/python}"

# SLAM3R uses Hub model IDs, so populate its normal Hub cache.
export SLAM_HUB_CACHE="${SLAM_HUB_CACHE:-$V2S_MODELS/hub}"
export SPATIAL_MODEL="${SPATIAL_MODEL:-$V2S_MODELS/spatiallm}"
export SAM3_CHECKPOINT="${SAM3_CHECKPOINT:-$V2S_MODELS/sam3/sam3.pt}"
export SAM3D_CHECKPOINT="${SAM3D_CHECKPOINT:-$V2S_MODELS/sam3d/checkpoints/pipeline.yaml}"
