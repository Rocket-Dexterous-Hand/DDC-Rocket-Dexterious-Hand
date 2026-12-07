"""Generate one GLB per reviewed mask using the upstream SAM 3D notebook API."""
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

os.environ.setdefault("LIDRA_SKIP_INIT", "true")
os.environ["CONDA_PREFIX"] = sys.prefix
for dest, src in (("TORCH_HOME", "SAM3D_TORCH_HOME"), ("HF_HUB_CACHE", "SAM3D_HF_HUB_CACHE"),
                  ("HUGGINGFACE_HUB_CACHE", "SAM3D_HF_HUB_CACHE")):
    if src in os.environ:
        os.environ[dest] = os.environ[src]

source = Path(os.environ["SAM3D_DIR"]).resolve()
sys.path[:0] = [str(source / "notebook"), str(source)]
from inference import Inference

run = Path(os.environ["V2S_OUTPUT"])
assets = run / "assets"
assets.mkdir(exist_ok=True)
model = Inference(os.environ["SAM3D_CHECKPOINT"], compile=False)
for seed, item in enumerate(json.loads((run / "assets_input.json").read_text())["objects"]):
    image = np.asarray(Image.open(item["reconstruction_crop"]).convert("RGB"))
    mask = np.asarray(Image.open(item["reconstruction_mask"]).convert("L")) > 0
    if mask.shape != image.shape[:2] or not mask.any():
        raise ValueError(f"Invalid mask for {item['id']}")
    mesh = model(image, mask, seed=seed)["glb"]
    path = assets / (item["id"] + ".glb")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(mesh.export(file_type="glb"))
    tmp.replace(path)
