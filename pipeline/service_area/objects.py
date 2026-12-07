"""Select one well-visible service-area asset per requested category."""
import json
import os
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, os.environ["SAM3_WORKER_DIR"])
from sam3_worker import Segmenter

run = Path(sys.argv[1]).resolve()
frames = sorted((run / "frames").glob("*.jpg"))
model = Segmenter(os.environ["SAM3_CHECKPOINT"], "cuda")
best = {}
for index in sorted({round(p * (len(frames) - 1)) for p in (.03, .30, .52, .77)}):
    source = frames[index]
    folder = run / "sampling" / f"frame_{index * 3:04d}"
    folder.mkdir(parents=True, exist_ok=True)
    labels = {"shelving unit": "rack", "cardboard box": "box"}
    detections = model.segment(dict(image=str(source), categories=[[k, None, None] for k in labels],
                                    mask_dir=str(folder / "masks")))
    (folder / "detections.json").write_text(json.dumps(detections, indent=2))
    width, height = detections["image_size"]
    for row in detections["objects"]:
        x0, y0, x1, y1 = row["mask_bbox_px"]
        clipped = min(x0, y0, width-x1, height-y1) <= 3
        score = row["score"] * ((x1-x0)*(y1-y0))**.5 * (.4 if clipped else 1)
        label = labels[row["category"]]
        if label not in best or score > best[label][0]:
            best[label] = score, row, source, index
assets = []
for label, (_, row, source, index) in best.items():
    folder = run / "sampling" / label
    folder.mkdir(exist_ok=True)
    with Image.open(source) as im, Image.open(row["mask"]) as mask:
        x0, y0, x1, y1 = row["mask_bbox_px"]
        pad = round(.15 * max(x1-x0, y1-y0))
        box = max(0, x0-pad), max(0, y0-pad), min(im.width, x1+pad), min(im.height, y1+pad)
        im.crop(box).save(folder / "rgb.png")
        mask.crop(box).save(folder / "mask.png")
    assets.append(dict(id=label, frame=index*3, source_mask=row["mask"], crop_origin=box[:2],
                       reconstruction_crop=str(folder/"rgb.png"), reconstruction_mask=str(folder/"mask.png")))
(run/"assets_input.json").write_text(json.dumps({"objects": assets}, indent=2))
